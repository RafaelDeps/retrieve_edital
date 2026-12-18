"""
Entrada dos pedidos de geração (spec 022, substitui o cadastro de fontes da 015 e da 018).

Duas portas, as mesmas de antes:

- indicação de edital publicada (`from_published`): a página de editais vem do campo opcional do formulário
  ou é deduzida e confirmada (`discover_listing`);
- issue `[Fonte]` do formulário "Indicar fonte de editais" (`from_source_forms`).

Em vez de criar uma fonte ativa, cada uma vira um **pedido pendente** no registro. As travas sem IA (domínio
coberto, host genérico, página duplicada) barram antes de qualquer chamada à IA; a confirmação da página
usa o pré-filtro e a IA como na 015. IA indisponível não grava nada: a issue volta na execução seguinte.
"""

import logging
import os
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from src import indicadas_store as store
from src import rejection_store
from src.components.sources.comunidade_source import is_valid_url
from src.components.sources.listing_discovery import DiscoveryResult, discover_listing
from src.components.sources.source_suggestion import is_fonte, parse_fonte
from src.indicadas import replies

logger = logging.getLogger(__name__)

REJECTION_KEY = "fontes_formulario"
RETRY_DAYS = 3
MAX_ATTEMPTS = 3
# Validade do registro das tentativas: longa o bastante para contar as três.
ATTEMPTS_TTL_DAYS = 30
UNREACHABLE_REASON = "página inacessível (tentativa {n})"
MAX_FORMS_ENV = "INDICADAS_MAX_FORMULARIOS"
DEFAULT_MAX_FORMS = 5


def _max_forms(environ) -> int:
    try:
        value = int((environ.get(MAX_FORMS_ENV) or "").strip() or DEFAULT_MAX_FORMS)
    except ValueError:
        value = 0
    return value if value > 0 else DEFAULT_MAX_FORMS


def _waiting_retry(path: str, page: str, today: date) -> Tuple[bool, int]:
    """(ainda dentro da espera de 3 dias, tentativas já feitas)."""
    entry = rejection_store.get_entry(REJECTION_KEY, page, path=path)
    if not entry or not (entry.get("motivo") or "").startswith("página inacessível"):
        return False, 0
    try:
        attempts = int(entry["motivo"].rsplit(" ", 1)[-1].rstrip(")"))
        since = date.fromisoformat(entry.get("recusado_em") or "")
    except (ValueError, KeyError):
        return False, 0
    return today - since < timedelta(days=RETRY_DAYS), attempts


def _confirm(fields, data, page, extraction_service, fetch_html, environ) -> DiscoveryResult:
    """Confirma a página informada e, sem sucesso, as deduzidas do exemplo (spec 015)."""
    blocked = lambda candidate: store.creation_block(data, candidate)  # noqa: E731
    budget = store.setting(store.MAX_CONFIRMATIONS_ENV, environ)
    exemplo = fields["exemplo_edital"] if is_valid_url(fields["exemplo_edital"]) else ""
    found = discover_listing(exemplo, page, fetch_html, extraction_service, blocked=blocked,
                             environ=environ, max_confirmations=budget)
    if found.page or found.pendente or not exemplo:
        return found
    deduced = discover_listing(exemplo, "", fetch_html, extraction_service, blocked=blocked,
                               environ=environ, max_confirmations=max(0, budget - found.confirmations))
    if deduced.page or deduced.pendente:
        return deduced
    # A página informada decide se foi "não abriu" ou "não é lista".
    return found


def _refuse(data, number, page_input, motivo, today) -> None:
    logger.info("Formulário de fonte #%s: recusado (%s): %s", number, motivo, page_input)
    store.add_pedido(data, store.pedido_id(issue=number), store.TIPO_NOVA, store.ORIGEM_FORMULARIO,
                     page_input, "", number, today, estado=store.BARRADO, motivo=motivo)


def _handle_form(issue, data, today, extraction_service, fetch_html, rejections_path, environ) -> bool:
    """Trata uma issue `[Fonte]`; devolve True quando o registro mudou."""
    number = issue.get("number")
    if store.pedido_id(issue=number) in data["pedidos"]:
        return False
    fields = parse_fonte(issue.get("body") or "")
    page_input = fields["pagina_editais"]
    if not is_valid_url(page_input):
        _refuse(data, number, page_input, replies.REASON_INVALID, today)
        return True
    page = store.canonical_page(page_input)
    block = store.creation_block(data, page)
    if block:
        _refuse(data, number, page, replies.block_text(block), today)
        return True
    waiting, attempts = _waiting_retry(rejections_path, page, today)
    if waiting:
        return False

    found = _confirm(fields, data, page, extraction_service, fetch_html, environ)
    if found.pendente:
        logger.info("Formulário de fonte #%s: adiado (IA indisponível): %s", number, page)
        return False
    if found.page is None:
        if found.unreachable:
            attempts += 1
            rejection_store.record(REJECTION_KEY, {page: UNREACHABLE_REASON.format(n=attempts)},
                                   path=rejections_path, today=today, ttl_days=ATTEMPTS_TTL_DAYS)
            if attempts >= MAX_ATTEMPTS:
                _refuse(data, number, page, replies.REASON_UNREACHABLE_FINAL, today)
                return True
            logger.info("Formulário de fonte #%s: página não abriu (tentativa %s): %s", number, attempts, page)
            return False
        _refuse(data, number, page, replies.REASON_NOT_LISTING, today)
        return True

    confirmed = found.page
    block = store.creation_block(data, confirmed)
    if block:
        _refuse(data, number, confirmed, replies.block_text(block), today)
        return True
    store.add_pedido(data, store.pedido_id(issue=number), store.TIPO_NOVA, store.ORIGEM_FORMULARIO, confirmed,
                     fields["instituicao"] or store.domain_of(confirmed), number, today)
    logger.info("Formulário de fonte #%s: pedido criado: %s", number, confirmed)
    return True


def from_source_forms(
    client, today: date, registry_path: str, extraction_service, fetch_html: Callable[[str], str], environ=os.environ,
) -> int:
    """Pedidos novos a partir das issues `[Fonte]` abertas; devolve quantos mudaram o registro."""
    try:
        issues = [issue for issue in client.list_open() if is_fonte(issue)]
    except Exception as exc:
        logger.error("Formulários de fonte não lidos (%s): %s", type(exc).__name__, exc)
        return 0
    if not issues:
        return 0
    data = store.load(registry_path)
    issues = [issue for issue in issues if store.pedido_id(issue=issue.get("number")) not in data["pedidos"]]
    limit = _max_forms(environ)
    if len(issues) > limit:
        logger.info("Formulários de fonte além do teto (%s): %s ficam para a próxima execução.", limit, len(issues) - limit)
    rejections_path = os.path.join(os.path.dirname(registry_path) or ".", os.path.basename(rejection_store.DEFAULT_PATH))
    changed = 0
    for issue in issues[:limit]:
        try:
            changed += 1 if _handle_form(issue, data, today, extraction_service, fetch_html, rejections_path, environ) else 0
        except Exception as exc:
            logger.error("Formulário de fonte #%s falhou (%s): %s", issue.get("number"), type(exc).__name__, exc)
    if changed:
        store.save(data, registry_path)
    return changed


def from_published(
    data: Dict, link: str, fields: Dict[str, str], issue: int, agency: str, extraction_service,
    fetch_html: Callable[[str], str], today: date, environ=os.environ,
) -> Optional[Dict]:
    """
    Pedido a partir de uma indicação de edital **publicada**: a página de editais vem do formulário ou é
    deduzida e confirmada. Sem página confirmada, trava ou pedido repetido, não cria nada (só log).
    """
    if store.is_covered(link):
        logger.info("Indicação #%s: edital de fonte própria; sem pedido.", issue)
        return None
    if store.pedido_id(issue=issue) in data["pedidos"]:
        return None
    found = discover_listing(link, fields.get("pagina_editais", ""), fetch_html, extraction_service,
                             blocked=lambda page: store.creation_block(data, page), environ=environ)
    if found.page is None:
        logger.info("Indicação #%s: sem pedido (%s).", issue, found.motivo)
        return None
    # Quem publica a lista é a instituição do formulário; o órgão lido do edital pode ser só o financiador.
    institution = (fields.get("orgao") or agency or "").strip()
    return store.add_pedido(data, store.pedido_id(issue=issue), store.TIPO_NOVA, store.ORIGEM_INDICACAO,
                            found.page, institution, issue, today)
