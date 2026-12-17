"""
Leitura diária dos scrapers indicados e aprovados (spec 022).

O roteiro (ler, transformar, estatísticas, recusas e erros, gravar, indexar) é o comum de
`src/flows/common.py`, com a checagem contra o acervo ligada (spec 017). Antes de ler, o passo sincroniza o
registro com o código (`src.indicadas.sync`): scraper novo = PR aprovado, `hash` novo numa fonte desativada
= correção aprovada. Depois de ler, grava a saúde de cada scraper; 14 dias seguidos sem ler editais
desativam a fonte e enfileiram o pedido de correção, que o job `gerar-fontes` atende.
"""

import logging
import os
import sys
from dataclasses import replace
from datetime import date
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv

from src import indicadas_store as store
from src import rejection_store  # noqa: F401  (os testes trocam funções deste módulo)
from src.components.sources.indicada_source import IndicadaSource
from src.core.interfaces import ISink, ISource, ITransform
from src.domain.models import EditalDomain, RawEdital
from src.flows.common import FlowSpec, PipelineResult, run_standard_pipeline
from src.flows.source_health import alert_disabled_sources, publish_summary, sources_summary
from src.indicadas import discovery, sync
from src.processed_store import DEFAULT_PATH

load_dotenv()

logger = logging.getLogger(__name__)

SPEC = FlowSpec("indicadas", "Fontes indicadas", check_collection=True)
DISABLE_REASON = "{days} dias seguidos sem ler editais ({error})"
CORRECTION_REASON = "{days} dias seguidos sem ler editais ({error})"


def flow_spec(environ=os.environ) -> FlowSpec:
    """O `SPEC` com a validade das recusas "prazo encerrado" lida do ambiente."""
    return replace(SPEC, closed_rejection_ttl_days=store.setting(store.CLOSED_TTL_ENV, environ))


def apply_health(source, data: Dict[str, Any], today: date, max_days: int) -> Dict[str, object]:
    """
    Grava no registro (em memória) a leitura do dia de cada scraper; desativa os que passaram de `max_days`
    dias sem ler editais e enfileira a correção. Devolve os campos da linha `[flow-stats]`.
    """
    disabled: List[str] = []
    corrections = 0
    for key, (ok, error) in source.health.items():
        if not store.record_read(data, key, ok, error, today, max_days, had_turn=key not in source.starved):
            continue
        fonte = data["fontes"][key]
        reason = DISABLE_REASON.format(days=max_days, error=error)
        store.disable(data, key, reason, today)
        disabled.append(store.domain_of(fonte["pagina"]))
        if store.enqueue_correction(data, key, today, CORRECTION_REASON.format(days=max_days, error=error)):
            corrections += 1
        logger.warning("Fonte %s desativada: %s", key, reason)
    return {
        "sources_failed": source.failed_sources(),
        "sources_disabled": ",".join(disabled),
        "deferred_by_cap": source.deferred_by_cap,
        "corrections": corrections,
    }


def run_pipeline(
    source: Optional[ISource[RawEdital]] = None,
    transform: Optional[ITransform[RawEdital, EditalDomain]] = None,
    sink: Optional[ISink[EditalDomain]] = None,
    registry_path: str = store.DEFAULT_PATH,
    processed_index_path: str = DEFAULT_PATH,
    today: Optional[date] = None,
    scrapers_dir: str = discovery.DEFAULT_DIRECTORY,
    source_options: Optional[Dict[str, object]] = None,
    alerts_client=None,
    pr_client=None,
    environ=os.environ,
) -> PipelineResult:
    """
    Lê os scrapers ativos pelo roteiro comum e grava a saúde no registro.

    `source_options` vai para o construtor do `IndicadaSource` (os testes trocam a rede por páginas de
    fixture); `today` conta os dias sem leitura.
    """
    today = today or date.today()
    data = store.load(registry_path)
    found = discovery.discover(scrapers_dir)
    synced = sync.sync(data, found, today, pr_client)
    for name, reason in found.ignorados:
        logger.error("Scraper ignorado (%s): %s", name, reason)
    # Quem leu há mais tempo (ou nunca) vai primeiro: o teto por execução dá a vez a todos (rodízio).
    active = sorted(
        (s for s in found.scrapers if data["fontes"][s.fonte_key]["estado"] == store.FONTE_ATIVA),
        key=lambda s: (data["fontes"][s.fonte_key]["ultima_leitura_em"] or "", s.fonte_key),
    )
    built = {}

    def make_source(seen):
        options = {"today": today, **(source_options or {})}
        built["source"] = IndicadaSource(active, seen=seen, **options)
        return built["source"]

    if alerts_client is None:
        from src.components.sources.github_issues import CollectorIssuesClient

        alerts_client = CollectorIssuesClient()

    def extra_stats(read_source):
        stats = apply_health(read_source, data, today, store.setting(store.DAYS_WITHOUT_READING_ENV, environ))
        stats["alerts"] = alert_disabled_sources(data["fontes"], alerts_client, today)
        stats.pop("corrections", None)
        return stats

    result = run_standard_pipeline(
        flow_spec(environ),
        make_source,
        source=source,
        transform=transform,
        sink=sink,
        processed_index_path=processed_index_path,
        extra_stats=extra_stats,
        today=today,
    )
    store.save(data, registry_path)
    logger.info(
        "Fontes indicadas: %s ativas, %s aprovadas agora, %s reativadas, %s PRs fechados sem merge, %s arquivos ignorados.",
        len(active), len(synced.approved), len(synced.reactivated), len(synced.closed_without_merge), len(found.ignorados),
    )
    publish_sources_summary(data, sink, environ)
    return result


def publish_sources_summary(data, sink, environ=os.environ) -> None:
    """Tabelas das fontes e dos pedidos no resumo da execução; falha só vai para o log."""
    from src.components.transforms import collection_index

    try:
        output_dir = getattr(sink, "output_dir", None) or collection_index.DEFAULT_OUTPUT_DIR
        archive_dir = getattr(sink, "archive_dir", None) or collection_index.DEFAULT_ARCHIVE_DIR
        publish_summary(sources_summary(data, output_dir, archive_dir), environ)
    except Exception as exc:
        logger.error("Resumo das fontes indicadas não publicado (%s): %s", type(exc).__name__, exc)


def main(registry_path: str = store.DEFAULT_PATH) -> int:
    logging.basicConfig(level=logging.INFO)
    try:
        from src.indicadas.pull_requests import PullRequestsClient

        run_pipeline(registry_path=registry_path, pr_client=PullRequestsClient(token=os.getenv("GITHUB_TOKEN", "")))
    except store.IndicadasStoreError as exc:
        logger.error("Fontes indicadas: %s. O registro não foi regravado.", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
