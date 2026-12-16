"""
Leitura diária das fontes da comunidade (spec 015).

Roda logo depois do fluxo COMUNIDADE: a fonte criada por uma indicação hoje já é
lida hoje. Usa o roteiro comum com a chave de índice `fontes_comunidade` (o JSON
do edital continua com `fonte_key: "comunidade"`) e recusas "prazo encerrado"
com validade de um ano. Depois da leitura, grava a saúde de cada fonte no
cadastro: falha conta por dia e, no limite, desativa a fonte.
"""

import logging
import os
import sys
from dataclasses import replace
from datetime import date
from typing import Dict, Optional

from dotenv import load_dotenv

from src import community_sources_store as store
from src import rejection_store  # noqa: F401  (os testes trocam funções deste módulo)
from src.components.sources.fontes_comunidade_source import FontesComunidadeSource
from src.core.interfaces import ISink, ISource, ITransform
from src.domain.models import EditalDomain, RawEdital
from src.flows.common import FlowSpec, PipelineResult, run_standard_pipeline
from src.processed_store import DEFAULT_PATH

load_dotenv()

logger = logging.getLogger(__name__)

SPEC = FlowSpec("fontes_comunidade", "Fontes da comunidade", check_collection=True)


def flow_spec(environ=os.environ) -> FlowSpec:
    """O `SPEC` com a validade das recusas "prazo encerrado" lida do ambiente."""
    return replace(SPEC, closed_rejection_ttl_days=store.setting(store.CLOSED_TTL_ENV, environ))


def apply_health(source, today: date, max_days: int) -> Dict[str, object]:
    """
    Grava no cadastro (em memória) a leitura do dia de cada fonte e devolve os
    campos da spec 015 para a linha `[flow-stats]`.
    """
    data = source.data
    disabled = []
    for page, reason in source.to_disable.items():
        store.disable(data, page, reason, today)
        disabled.append(data[page]["dominio"])
    for page, (ok, error) in source.health.items():
        had_turn = page not in source.starved
        if store.record_read(data, page, ok, error, today, max_days, had_turn=had_turn):
            disabled.append(data[page]["dominio"])
    return {
        "sources_failed": source.failed_sources(),
        "sources_disabled": ",".join(disabled),
        "deferred_by_cap": source.deferred_by_cap,
    }


def run_pipeline(
    source: Optional[ISource[RawEdital]] = None,
    transform: Optional[ITransform[RawEdital, EditalDomain]] = None,
    sink: Optional[ISink[EditalDomain]] = None,
    store_path: str = store.DEFAULT_PATH,
    processed_index_path: str = DEFAULT_PATH,
    today: Optional[date] = None,
    source_options: Optional[Dict[str, object]] = None,
) -> PipelineResult:
    """
    Lê as fontes ativas pelo roteiro comum e grava a saúde no cadastro.

    `source_options` vai para o construtor da `FontesComunidadeSource` (os testes
    trocam a rede por páginas de fixture); `today` conta os dias de falha.
    """
    today = today or date.today()
    built = {}

    def make_source(seen):
        options = {"today": today, **(source_options or {})}
        built["source"] = FontesComunidadeSource(store_path=store_path, seen=seen, **options)
        return built["source"]

    def extra_stats(read_source):
        return apply_health(read_source, today, store.setting(store.FAILURE_DAYS_ENV))

    result = run_standard_pipeline(
        flow_spec(),
        make_source,
        source=source,
        transform=transform,
        sink=sink,
        processed_index_path=processed_index_path,
        extra_stats=extra_stats,
        today=today,
    )
    read_source = source or built["source"]
    path = getattr(read_source, "store_path", store_path)
    if read_source.data or os.path.exists(path):
        store.save(read_source.data, path)
    return result


def main(store_path: str = store.DEFAULT_PATH) -> int:
    logging.basicConfig(level=logging.INFO)
    try:
        run_pipeline(store_path=store_path)
    except store.CommunitySourcesError as exc:
        logger.error("Fontes da comunidade: %s. O cadastro não foi regravado.", exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
