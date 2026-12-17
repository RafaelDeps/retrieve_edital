"""
Relatório de uma leitura real do scraper (spec 022, FR-002, research.md R8).

Roda o `IndicadaSource` sobre a página que acabou de ser baixada, lê no máximo `max_items` editais pelo
caminho comum (a mesma transformação das outras fontes) e **não grava nada**: nem acervo, nem índices. O
resultado vai no PR para o mantenedor decidir o merge sem rodar nada. Sem cota de IA, o relatório traz só
os títulos e o PR abre mesmo assim: o que se valida é o scraper, não a cota do dia.
"""

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, List, Optional

from src.components.sources.indicada_source import IndicadaSource
from src.indicadas.discovery import Scraper

logger = logging.getLogger(__name__)

STATE_READ = "lido"
STATE_UNAVAILABLE = "prazo não lido (IA indisponível)"


@dataclass
class Row:
    titulo: str
    prazo: str
    link: str
    estado: str


@dataclass
class Report:
    total_links: int = 0
    rows: List[Row] = field(default_factory=list)
    markdown: str = ""


def _render(scraper: Scraper, total: int, rows: List[Row], today: date) -> str:
    lines = [
        f"### Leitura real ({today.isoformat()})",
        f"- Links de edital encontrados: {total}",
        f"- Lidos para este relatório: {len(rows)} (nenhum foi gravado no acervo)",
        "",
    ]
    if rows:
        lines += ["| Título | Prazo | Link | Situação |", "|---|---|---|---|"]
        for row in rows:
            title = (row.titulo or "(sem título)").replace("|", "/").replace("\n", " ")
            lines.append(f"| {title} | {row.prazo or '—'} | {row.link} | {row.estado} |")
    else:
        lines.append("Nenhum edital lido.")
    return "\n".join(lines) + "\n"


def build(
    scraper: Scraper,
    html: str,
    transform,
    today: date,
    max_items: int,
    fetch_document: Callable,
    run_function: Optional[Callable] = None,
) -> Report:
    """O relatório da leitura de `html` (a página indicada, baixada agora) pelo scraper."""
    source = IndicadaSource(
        [scraper],
        fetch_html=lambda url: html,
        fetch_document=fetch_document,
        known_links=lambda: set(),
        run_function=run_function,
        max_links_per_source=max_items,
        max_links_per_run=max_items,
        max_pages=0,
        use_browser=False,
        today=today,
    )
    raws = source.read()
    rows: List[Row] = []
    for raw in raws:
        domain = transform.process(raw)
        if domain is not None:
            rows.append(Row(domain.nome, domain.data_encerramento or "", raw.url, STATE_READ))
            continue
        if raw.url in getattr(transform, "deferred", []):
            rows.append(Row(raw.title, "", raw.url, STATE_UNAVAILABLE))
            continue
        reason = (getattr(transform, "rejections", {}) or {}).get(raw.url, "recusado")
        rows.append(Row(raw.title, "", raw.url, f"recusado: {reason}"))
    report = Report(source.last_listing_count, rows)
    report.markdown = _render(scraper, report.total_links, rows, today)
    return report
