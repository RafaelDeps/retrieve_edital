import logging
from datetime import date
from typing import Callable, Dict, Optional

from dotenv import load_dotenv

from src.components.sources.comunidade_source import (
    REASON_INVALID_LINK,
    RESULT_ALREADY,
    RESULT_REFUSED,
    ComunidadeSource,
)
from src.components.sources.github_issues import IndicacoesClient
from src.components.sources.listing_discovery import discover_listing
from src.components.transforms.collection_guard import JOINED_REPLY
from src import community_complements_store as complements
from src import community_sources_store as store
from src.core.interfaces import ISink, ISource, ITransform
from src.domain.models import EditalDomain, RawEdital
from src.flows.common import FlowSpec, PipelineResult, run_standard_pipeline, transform_error_ttl_days
from src import rejection_store  # noqa: F401  (os testes trocam funções deste módulo)
from src.processed_store import DEFAULT_PATH

load_dotenv()

logger = logging.getLogger(__name__)

SPEC = FlowSpec("comunidade", "Indicações da comunidade", check_collection=True)
SIGNATURE = "\n\n— coletor do Portal de Editais (resposta automática)"
MONITORING_PHRASE = "📡 A partir de agora o portal acompanha os editais de {instituicao} em {pagina}."
# Spec 017: respostas da checagem contra o acervo.
DUPLICATE_REPLY = "✅ Já está no portal por {fonte}: {link}"
PENDING_REPLY = (
    "⏳ É uma alteração de um edital que ainda não está no portal. Ela fica guardada e entra no "
    "edital quando ele for publicado. Se puder, indique também o edital original pelo formulário do portal."
)


def run_pipeline(
    source: Optional[ISource[RawEdital]] = None,
    transform: Optional[ITransform[RawEdital, EditalDomain]] = None,
    sink: Optional[ISink[EditalDomain]] = None,
    client: Optional[IndicacoesClient] = None,
    processed_index_path: str = DEFAULT_PATH,
    store_path: str = store.DEFAULT_PATH,
    fetch_html: Optional[Callable[[str], str]] = None,
    today: Optional[date] = None,
    source_options: Optional[Dict] = None,
) -> PipelineResult:
    """
    Indicações de editais feitas pela comunidade no portal (spec 009).

    O roteiro comum lê, filtra, publica e registra; depois, cada indicação lida
    recebe a resposta na própria issue (só com PORTAL_ISSUES_TOKEN).

    Spec 015: a indicação publicada nesta execução promove a página de editais
    da instituição a fonte da comunidade (`promote_published`), e as fontes
    pendentes da semana anterior são ativadas no começo (`activate_pending`).
    """
    from src.components.transforms.edital_normalizer import EditalNormalizer

    client = client or IndicacoesClient()
    transform = transform or EditalNormalizer()
    extraction_service = getattr(transform, "extraction_service", None)
    today = today or date.today()
    if fetch_html is None:
        from src.components.sources.fontes_comunidade_source import ListingFetcher

        fetch_html = ListingFetcher(source_name="Comunidade")
    built = {}
    activate_pending(client, today, store_path, extraction_service, fetch_html)
    # Spec 018: issues "[Fonte]" do formulário "Indicar fonte de editais".
    handle_source_forms(client, today, store_path, extraction_service, fetch_html)

    def make_source(seen):
        reasons = rejection_store.get_active_reasons(SPEC.fonte_key)
        built["source"] = ComunidadeSource(
            client=client,
            resolved_links=seen,
            resolved_reasons=reasons,
            pending_links=_pending_links(processed_index_path),
            **(source_options or {}),
        )
        return built["source"]

    result = run_standard_pipeline(
        SPEC,
        make_source,
        source=source,
        transform=transform,
        sink=sink,
        processed_index_path=processed_index_path,
        today=today,
    )
    read_source = source or built.get("source")
    monitoring = promote_published(read_source, result, extraction_service, today, store_path, fetch_html)
    reply_all(read_source, result, client, monitoring)
    send_queued_replies(client, processed_index_path)
    return result


def _pending_links(processed_index_path: str) -> set:
    try:
        return complements.pending_links(complements.load(complements.path_next_to(processed_index_path)))
    except complements.ComplementsStoreError as exc:
        logger.error("Alterações pendentes não carregadas: %s", exc)
        return set()


def send_queued_replies(client, processed_index_path: str) -> int:
    """
    Respostas guardadas pela checagem (spec 017): alteração pendente juntada ao
    edital original numa execução seguinte. Sem token, ficam na fila.
    """
    path = complements.path_next_to(processed_index_path)
    try:
        data = complements.load(path)
    except complements.ComplementsStoreError as exc:
        logger.error("Respostas guardadas não enviadas: %s", exc)
        return 0
    if not data["respostas"]:
        return 0
    if not getattr(client, "can_reply", False):
        logger.info("Respostas guardadas puladas (sem PORTAL_ISSUES_TOKEN): %s.", len(data["respostas"]))
        return 0
    sent, kept = 0, []
    for reply in complements.take_replies(data):
        try:
            client.comment(reply["issue"], reply["texto"] + SIGNATURE)
            client.close(reply["issue"])
            sent += 1
        except Exception as exc:
            logger.error("Falha ao responder a indicação #%s: %s", reply.get("issue"), exc)
            kept.append(reply)
    data["respostas"] = kept
    complements.save(data, path)
    return sent


def handle_source_forms(client, today: date, store_path: str, extraction_service, fetch_html) -> int:
    """
    Cadastra as fontes indicadas pelo formulário do portal e responde as issues
    (spec 018). Uma falha aqui só vai para o log: as indicações de edital seguem.
    """
    from src.flows.source_suggestions import register_suggested_sources

    if extraction_service is None or fetch_html is None:
        return 0
    try:
        outcome = register_suggested_sources(client, today, store_path, extraction_service, fetch_html)
    except store.CommunitySourcesError as exc:
        logger.error("Formulários de fonte não tratados: %s", exc)
        return 0
    if not outcome.replies:
        return 0
    if not getattr(client, "can_reply", False):
        logger.info("Respostas de fonte puladas (sem PORTAL_ISSUES_TOKEN): %s.", len(outcome.replies))
        return 0
    sent = 0
    for number, text, close in outcome.replies:
        try:
            client.comment(number, text + SIGNATURE)
            if close:
                client.close(number)
            sent += 1
        except Exception as exc:
            logger.error("Falha ao responder o formulário de fonte #%s: %s", number, exc)
    return sent


def monitoring_phrase(entry: Dict) -> str:
    return MONITORING_PHRASE.format(
        instituicao=entry.get("instituicao") or entry.get("dominio") or "", pagina=entry["pagina"]
    )


def _promote_one(data, link, fields, issue, agency, extraction_service, fetch_html, today) -> Optional[Dict]:
    """A fonte cadastrada a partir de uma indicação publicada, ou None (com o motivo no log)."""
    if store.is_covered(link):
        logger.info("Indicação #%s: edital de fonte própria; sem fonte nova.", issue)
        return None
    found = discover_listing(
        link,
        fields.get("pagina_editais", ""),
        fetch_html,
        extraction_service,
        blocked=lambda page: store.creation_block(data, page, today, check_weekly=False),
    )
    if found.page is None:
        logger.info("Indicação #%s: sem fonte nova (%s).", issue, found.motivo)
        return None
    pending_reason = ""
    if found.pendente:
        pending_reason = store.PENDING_AI
    elif store.weekly_cap_reached(data, today):
        pending_reason = store.BLOCK_WEEKLY_CAP
    # Quem publica a lista é a instituição do formulário; o órgão lido do edital
    # pode ser só o financiador (PIC Jr da UFMG saiu como "FAPEMIG", 10/12/2026).
    institution = (fields.get("orgao") or agency or "").strip()
    return store.add(data, found.page, institution, issue, link, found.descoberta, today, pending_reason)


def promote_published(
    source,
    result: PipelineResult,
    extraction_service,
    today: date,
    store_path: str = store.DEFAULT_PATH,
    fetch_html: Optional[Callable[[str], str]] = None,
) -> Dict[str, str]:
    """
    Cada indicação publicada nesta execução tenta virar fonte da comunidade
    (spec 015). Devolve `{link: frase 📡}` das fontes que nasceram ativas; uma
    falha aqui só vai para o log, nunca impede a resposta na issue.
    """
    issues = getattr(source, "issues_by_link", None) or {}
    published = [link for link in result.persisted if link in issues]
    if not published or extraction_service is None or fetch_html is None:
        return {}
    try:
        data = store.load(store_path)
    except store.CommunitySourcesError as exc:
        logger.error("Promoção a fonte da comunidade pulada: %s", exc)
        return {}
    fields_by_link = getattr(source, "fields_by_link", None) or {}
    phrases: Dict[str, str] = {}
    changed = False
    for link in published:
        try:
            entry = _promote_one(
                data, link, fields_by_link.get(link, {}), issues[link],
                result.agencies.get(link, ""), extraction_service, fetch_html, today,
            )
        except Exception as exc:
            logger.error("Promoção da indicação #%s falhou (%s): %s", issues[link], type(exc).__name__, exc)
            continue
        if entry is None:
            continue
        changed = True
        if entry["estado"] == store.STATE_ACTIVE:
            phrases[link] = monitoring_phrase(entry)
    if changed:
        store.save(data, store_path)
    return phrases


def activate_pending(
    client,
    today: date,
    store_path: str = store.DEFAULT_PATH,
    extraction_service=None,
    fetch_html: Optional[Callable[[str], str]] = None,
) -> int:
    """
    Ativa as fontes pendentes dentro do teto semanal e avisa na issue de origem.
    As pendentes por "IA indisponível" refazem a confirmação primeiro.
    """
    try:
        data = store.load(store_path)
    except store.CommunitySourcesError as exc:
        logger.error("Fontes pendentes não verificadas: %s", exc)
        return 0
    activated, changed = [], False
    for entry in store.pending(data):
        page = entry["pagina"]
        if store.is_covered(page):
            store.disable(data, page, store.BLOCK_COVERED, today)
            changed = True
            continue
        if store.weekly_cap_reached(data, today):
            break
        if entry.get("motivo_pendencia") == store.PENDING_AI:
            if extraction_service is None or fetch_html is None:
                continue
            found = discover_listing(entry.get("edital_origem") or page, page, fetch_html, extraction_service)
            if found.pendente:
                continue
            if found.page is None:
                store.disable(data, page, f"página não confirmada ({found.motivo})", today)
                changed = True
                continue
        store.activate(data, page, today)
        activated.append(entry)
        changed = True
    if changed:
        store.save(data, store_path)
    for entry in activated:
        _announce(client, entry)
    return len(activated)


def _announce(client, entry: Dict) -> None:
    number = entry.get("issue")
    if not number:
        return
    if not getattr(client, "can_reply", False):
        logger.info("Aviso de fonte ativada pulado (sem PORTAL_ISSUES_TOKEN): #%s.", number)
        return
    try:
        client.comment(number, monitoring_phrase(entry) + SIGNATURE)
        # Fonte pedida pelo formulário (spec 018): a issue ficou aberta à espera da
        # ativação; agora está resolvida.
        if entry.get("origem") == store.ORIGIN_FORM_SOURCE:
            client.close(number)
    except Exception as exc:
        logger.error("Falha ao avisar a indicação #%s da fonte ativada: %s", number, exc)


def build_replies(source, result: PipelineResult, monitoring: Optional[Dict[str, str]] = None) -> list:
    """(número da issue, texto, fechar?) para cada indicação resolvida nesta execução."""
    replies = []
    monitoring = monitoring or {}
    errors = {error.url: error for error in result.errors}
    for link, number in (getattr(source, "issues_by_link", None) or {}).items():
        if link in result.duplicates:
            fonte, original = result.duplicates[link]
            text, close = DUPLICATE_REPLY.format(fonte=fonte, link=original), True
        elif link in result.joined:
            text, close = JOINED_REPLY.format(nome=result.joined[link]), True
        elif link in result.pending:
            text, close = PENDING_REPLY, False
        elif link in result.persisted:
            text, close = f"✅ Publicado no portal: {result.persisted[link]}", True
            if link in monitoring:
                text += f"\n\n{monitoring[link]}"
        elif link in errors:
            text = (
                "❌ Não publicado por enquanto: erro ao ler o edital; nova tentativa em "
                f"{transform_error_ttl_days()} dias."
            )
            close = False
        elif link in result.rejections:
            text, close = f"❌ Não publicado: {result.rejections[link]}", True
        else:
            kind, reason = (getattr(source, "results", None) or {}).get(link, ("", ""))
            if kind == RESULT_ALREADY:
                text, close = "✅ Já está no portal.", True
            elif kind == RESULT_REFUSED:
                text, close = f"❌ Não publicado: {reason}", True
            else:
                continue  # adiado (IA indisponível) ou além do teto: volta na próxima execução
        replies.append((number, text + SIGNATURE, close))
    for number in getattr(source, "invalid_issues", None) or []:
        replies.append((number, f"❌ Não publicado: {REASON_INVALID_LINK}." + SIGNATURE, True))
    return replies


def reply_all(source, result: PipelineResult, client, monitoring: Optional[Dict[str, str]] = None) -> int:
    if source is None:
        return 0
    replies = build_replies(source, result, monitoring)
    if not replies:
        return 0
    if not getattr(client, "can_reply", False):
        logger.info("Respostas puladas (sem PORTAL_ISSUES_TOKEN): %s.", len(replies))
        return 0
    answered = 0
    for number, text, close in replies:
        try:
            client.comment(number, text)
            if close:
                client.close(number)
            answered += 1
        except Exception as exc:
            logger.error("Falha ao responder a indicação #%s: %s", number, exc)
    logger.info("Indicações respondidas: %s de %s.", answered, len(replies))
    return answered


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_pipeline()
