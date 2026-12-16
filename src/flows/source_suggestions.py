"""
Cadastro de fonte pelo formulário "Indicar fonte de editais" do portal (spec 018).

Antes, uma fonte da comunidade só nascia de uma indicação de edital publicada
(spec 015). Agora a issue `[Fonte]` traz a página de editais da instituição, e
este passo, que roda no fluxo de indicações:

1. aplica as travas da spec 015 sem IA (coberta por fonte própria, host
   genérico, já acompanhada, teto por domínio);
2. confirma a página com o pré-filtro e a IA (`discover_listing`) e, se ela não
   for confirmada e houver exemplo de edital, tenta as páginas deduzidas do
   exemplo; o teto de chamadas de IA vale para as duas tentativas juntas;
3. cadastra a fonte (ativa, ou pendente pelo teto semanal) ou reativa uma
   página desativada;
4. devolve a resposta de cada issue (quem envia é o fluxo, só com token).

IA indisponível não grava nada: a issue volta na execução seguinte. Página que
não abre ganha nova tentativa em 3 dias; na 3ª tentativa a issue é recusada.
"""

import logging
import os
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from src import community_sources_store as store
from src import rejection_store
from src.components.sources.comunidade_source import is_valid_url
from src.components.sources.listing_discovery import discover_listing
from src.components.sources.source_suggestion import is_fonte, parse_fonte

logger = logging.getLogger(__name__)

REJECTION_KEY = "fontes_formulario"
RETRY_DAYS = 3
MAX_ATTEMPTS = 3
# Validade do registro das tentativas: longa o bastante para contar as três.
ATTEMPTS_TTL_DAYS = 30
UNREACHABLE_REASON = "página inacessível (tentativa {n})"

ACTIVE_REPLY = "📡 A partir de agora o portal acompanha os editais de {instituicao} em {pagina}."
PENDING_REPLY = "⏳ Fonte aceita; entra na leitura em até 7 dias (limite de fontes novas por semana)."
REFUSED_REPLY = "❌ Fonte não cadastrada: {motivo}"

REASON_INVALID = "o link da página não é válido."
REASON_NOT_LISTING = (
    "a página não parece uma lista de editais. Indique a página onde a instituição lista os "
    "editais, não o link de um edital só."
)
REASON_UNREACHABLE_FINAL = "a página não abriu em 3 tentativas."
BLOCK_REASONS = {
    store.BLOCK_COVERED: "o portal já lê os editais dessa instituição pelas fontes próprias.",
    store.BLOCK_GENERIC: "o link não é a página de uma instituição.",
    store.BLOCK_DUPLICATE: "essa página já é acompanhada.",
    store.BLOCK_DOMAIN_CAP: "o portal já acompanha {n} páginas desse site.",
}

Reply = Tuple[int, str, bool]  # (issue, texto, fechar?)


@dataclass
class SuggestionsOutcome:
    replies: List[Reply] = field(default_factory=list)
    registered: List[str] = field(default_factory=list)
    deferred: List[int] = field(default_factory=list)


def _block_text(block: str, environ) -> str:
    text = BLOCK_REASONS.get(block, block)
    return text.format(n=store.setting(store.MAX_PER_DOMAIN_ENV, environ))


def _rejections_path(store_path: str) -> str:
    return os.path.join(os.path.dirname(store_path) or ".", os.path.basename(rejection_store.DEFAULT_PATH))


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


def _confirm(fields, data, page, today, extraction_service, fetch_html, environ):
    """Confirma a página informada e, sem sucesso, as deduzidas do exemplo (spec 015)."""
    blocked = lambda candidate: store.creation_block(  # noqa: E731
        data, candidate, today, check_weekly=False, environ=environ, allow_disabled=True
    )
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


def _handle(issue, data, today, extraction_service, fetch_html, rejections_path, environ, outcome) -> bool:
    """Trata uma issue; devolve True quando o cadastro mudou."""
    number = issue.get("number")
    fields = parse_fonte(issue.get("body") or "")
    page_input = fields["pagina_editais"]

    def refuse(motivo):
        logger.info("Formulário de fonte #%s: recusado (%s): %s", number, motivo, page_input)
        outcome.replies.append((number, REFUSED_REPLY.format(motivo=motivo), True))

    if not is_valid_url(page_input):
        refuse(REASON_INVALID)
        return False
    own = next((e for e in data.values() if e.get("issue") == number and e.get("origem") == store.ORIGIN_FORM_SOURCE
                and e.get("estado") == store.STATE_ACTIVE), None)
    if own is not None:
        # Cadastrada numa execução sem token: falta só a resposta.
        outcome.replies.append((number, ACTIVE_REPLY.format(instituicao=own["instituicao"], pagina=own["pagina"]), True))
        return False
    page = store.canonical_page(page_input)
    block = store.creation_block(data, page, today, check_weekly=False, environ=environ, allow_disabled=True)
    if block:
        refuse(_block_text(block, environ))
        return False
    waiting, attempts = _waiting_retry(rejections_path, page, today)
    if waiting:
        return False

    found = _confirm(fields, data, page, today, extraction_service, fetch_html, environ)
    if found.pendente:
        logger.info("Formulário de fonte #%s: adiado (IA indisponível): %s", number, page)
        outcome.deferred.append(number)
        return False
    if found.page is None:
        if found.unreachable:
            attempts += 1
            if attempts >= MAX_ATTEMPTS:
                refuse(REASON_UNREACHABLE_FINAL)
            else:
                logger.info("Formulário de fonte #%s: página não abriu (tentativa %s): %s", number, attempts, page)
            rejection_store.record(
                REJECTION_KEY, {page: UNREACHABLE_REASON.format(n=attempts)},
                path=rejections_path, today=today, ttl_days=ATTEMPTS_TTL_DAYS,
            )
            return False
        refuse(REASON_NOT_LISTING)
        return False

    confirmed = found.page
    instituicao = fields["instituicao"] or store.domain_of(confirmed)
    existing = store.find(data, confirmed)
    if existing is not None and data[existing].get("estado") == store.STATE_DISABLED:
        entry = store.reactivate(data, existing, number, today, fields["tipo_oferta"])
        entry["instituicao"] = instituicao
    elif existing is not None:
        refuse(_block_text(store.BLOCK_DUPLICATE, environ))
        return False
    else:
        pending = store.BLOCK_WEEKLY_CAP if store.weekly_cap_reached(data, today, environ) else ""
        entry = store.add(
            data, confirmed, instituicao, number, fields["exemplo_edital"], found.descoberta, today,
            pending, origem=store.ORIGIN_FORM_SOURCE, tipo_oferta=fields["tipo_oferta"],
        )
    outcome.registered.append(entry["pagina"])
    if entry["estado"] == store.STATE_ACTIVE:
        logger.info("Formulário de fonte #%s: fonte ativa: %s", number, entry["pagina"])
        text = ACTIVE_REPLY.format(instituicao=entry["instituicao"], pagina=entry["pagina"])
        outcome.replies.append((number, text, True))
    else:
        logger.info("Formulário de fonte #%s: fonte pendente (teto semanal): %s", number, entry["pagina"])
        outcome.replies.append((number, PENDING_REPLY, False))
    return True


def register_suggested_sources(
    client,
    today: date,
    store_path: str,
    extraction_service,
    fetch_html: Callable[[str], str],
    environ=os.environ,
) -> SuggestionsOutcome:
    """
    Trata as issues `[Fonte]` abertas, das mais antigas para as mais novas, até
    `FONTES_COMUNIDADE_MAX_FORMULARIOS`. As já ligadas a uma fonte pendente são
    puladas: a resposta vem na ativação (`activate_pending`).
    """
    outcome = SuggestionsOutcome()
    try:
        issues = [issue for issue in client.list_open() if is_fonte(issue)]
    except Exception as exc:
        logger.error("Formulários de fonte não lidos (%s): %s", type(exc).__name__, exc)
        return outcome
    if not issues:
        return outcome
    data = store.load(store_path)
    waiting_issues = {entry.get("issue") for entry in data.values() if entry.get("estado") == store.STATE_PENDING}
    issues = [issue for issue in issues if issue.get("number") not in waiting_issues]
    limit = store.setting(store.MAX_FORMS_ENV, environ)
    if len(issues) > limit:
        logger.info("Formulários de fonte além do teto (%s): %s ficam para a próxima execução.", limit, len(issues) - limit)
    rejections_path = _rejections_path(store_path)
    changed = False
    for issue in issues[:limit]:
        try:
            changed = _handle(issue, data, today, extraction_service, fetch_html, rejections_path, environ, outcome) or changed
        except Exception as exc:
            logger.error("Formulário de fonte #%s falhou (%s): %s", issue.get("number"), type(exc).__name__, exc)
    if changed:
        store.save(data, store_path)
    return outcome
