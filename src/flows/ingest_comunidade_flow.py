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
from src.components.transforms.collection_guard import JOINED_REPLY
from src import community_complements_store as complements
from src import indicadas_store as store
from src.core.interfaces import ISink, ISource, ITransform
from src.domain.models import EditalDomain, RawEdital
from src.flows.common import FlowSpec, PipelineResult, run_standard_pipeline, transform_error_ttl_days
from src import rejection_store  # noqa: F401  (os testes trocam funções deste módulo)
from src.indicadas import enqueue, replies as indicadas_replies
from src.processed_store import DEFAULT_PATH

load_dotenv()

logger = logging.getLogger(__name__)

SPEC = FlowSpec("comunidade", "Indicações da comunidade", check_collection=True)
SIGNATURE = "\n\n— coletor do Portal de Editais (resposta automática)"
# Spec 022: a página de editais da instituição vira um pedido de geração de scraper (PR aprovado depois).
GENERATION_PHRASE = indicadas_replies.RECEIVED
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
    registry_path: str = store.DEFAULT_PATH,
    fetch_html: Optional[Callable[[str], str]] = None,
    today: Optional[date] = None,
    source_options: Optional[Dict] = None,
) -> PipelineResult:
    """
    Indicações de editais feitas pela comunidade no portal (spec 009).

    O roteiro comum lê, filtra, publica e registra; depois, cada indicação lida
    recebe a resposta na própria issue (só com PORTAL_ISSUES_TOKEN).

    Spec 022: a indicação publicada nesta execução vira um pedido de geração do scraper da página de
    editais da instituição (`promote_published`), e as issues "[Fonte]" do formulário também
    (`enqueue.from_source_forms`). O scraper chega como PR e só depois de aprovado a página é lida.
    """
    from src.components.transforms.edital_normalizer import EditalNormalizer

    client = client or IndicacoesClient()
    transform = transform or EditalNormalizer()
    extraction_service = getattr(transform, "extraction_service", None)
    today = today or date.today()
    if fetch_html is None:
        from src.components.sources.listing_fetcher import ListingFetcher

        fetch_html = ListingFetcher(source_name="Comunidade")
    built = {}
    # Spec 018: issues "[Fonte]" do formulário "Indicar fonte de editais" viram pedidos de geração.
    handle_source_forms(client, today, registry_path, extraction_service, fetch_html)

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
    monitoring = promote_published(read_source, result, extraction_service, today, registry_path, fetch_html)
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


def handle_source_forms(client, today: date, registry_path: str, extraction_service, fetch_html) -> int:
    """
    Pedidos de geração a partir das issues "[Fonte]" do formulário do portal (spec 018 e 022). Uma falha aqui
    só vai para o log: as indicações de edital seguem.
    """
    if extraction_service is None or fetch_html is None:
        return 0
    try:
        return enqueue.from_source_forms(client, today, registry_path, extraction_service, fetch_html)
    except store.IndicadasStoreError as exc:
        logger.error("Formulários de fonte não tratados: %s", exc)
        return 0


def promote_published(
    source,
    result: PipelineResult,
    extraction_service,
    today: date,
    registry_path: str = store.DEFAULT_PATH,
    fetch_html: Optional[Callable[[str], str]] = None,
) -> Dict[str, str]:
    """
    Cada indicação publicada nesta execução vira um pedido de geração do scraper da página de editais da
    instituição (spec 022). Devolve `{link: frase}` dos pedidos criados, que a resposta da indicação repete;
    uma falha aqui só vai para o log, nunca impede a resposta na issue.
    """
    issues = getattr(source, "issues_by_link", None) or {}
    published = [link for link in result.persisted if link in issues]
    if not published or extraction_service is None or fetch_html is None:
        return {}
    try:
        data = store.load(registry_path)
    except store.IndicadasStoreError as exc:
        logger.error("Pedido de geração pulado: %s", exc)
        return {}
    fields_by_link = getattr(source, "fields_by_link", None) or {}
    phrases: Dict[str, str] = {}
    changed = False
    for link in published:
        try:
            pedido = enqueue.from_published(
                data, link, fields_by_link.get(link, {}), issues[link], result.agencies.get(link, ""),
                extraction_service, fetch_html, today,
            )
        except Exception as exc:
            logger.error("Pedido da indicação #%s falhou (%s): %s", issues[link], type(exc).__name__, exc)
            continue
        if pedido is None:
            continue
        changed = True
        # A frase vai junto com a resposta de "publicado": o passo de respostas não a repete.
        pedido["resposta_enviada"] = "pendente"
        phrases[link] = GENERATION_PHRASE
    if changed:
        store.save(data, registry_path)
    return phrases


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
