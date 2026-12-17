"""
Editais do MCTI a partir das notícias do ministério (spec 021).

O roteiro (ler, transformar, estatísticas, recusas e erros, gravar, indexar) é o
comum de `src/flows/common.py`. Esta fonte liga a checagem contra o acervo
(spec 017): chamadas em parceria podem já estar no portal por outra fonte.
"""

import logging
from datetime import date
from typing import Optional

from dotenv import load_dotenv

from src.components.sources.mcti_source import MctiSource
from src.core.interfaces import ISink, ISource, ITransform
from src.domain.models import EditalDomain, RawEdital
from src.flows.common import FlowSpec, PipelineResult, run_standard_pipeline
from src.processed_store import DEFAULT_PATH

load_dotenv()

logger = logging.getLogger(__name__)

SPEC = FlowSpec("mcti", "MCTI", check_collection=True)


def run_pipeline(
    source: Optional[ISource[RawEdital]] = None,
    transform: Optional[ITransform[RawEdital, EditalDomain]] = None,
    sink: Optional[ISink[EditalDomain]] = None,
    processed_index_path: str = DEFAULT_PATH,
    today: Optional[date] = None,
) -> PipelineResult:
    """Editais do MCTI, com o documento do edital como chave do índice de processados."""
    return run_standard_pipeline(
        SPEC,
        lambda seen: MctiSource(processed_urls=seen, today=today),
        source=source,
        transform=transform,
        sink=sink,
        processed_index_path=processed_index_path,
        today=today,
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_pipeline()
