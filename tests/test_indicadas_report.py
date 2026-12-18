"""Relatório da leitura real (spec 022, research.md R8): lê poucos editais e não grava nada."""

import hashlib
from datetime import date
from pathlib import Path

import pytest

from src.components.transforms.edital_normalizer import EditalNormalizer
from src.indicadas import discovery, report
from tests.fakes.fake_extraction_ai import FakeExtractionAI

FIXTURES = Path(__file__).parent / "fixtures" / "indicadas"
HTML = (FIXTURES / "paginas" / "lista_paginada.html").read_text(encoding="utf-8")
TODAY = date(2026, 12, 17)
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def scraper():
    return discovery.discover(str(FIXTURES / "exemplo")).scrapers[0]


def _build(scraper, ai, max_items=3):
    transform = EditalNormalizer(extraction_service=ai, today=TODAY)
    return report.build(scraper, HTML, transform, today=TODAY, max_items=max_items,
                        fetch_document=lambda url: (b"%PDF-1.4 falso", None, ""))


def test_reads_at_most_the_cap_and_lists_title_deadline_and_link(scraper):
    ai = FakeExtractionAI()
    result = _build(scraper, ai, max_items=2)
    assert result.total_links == 3 and len(result.rows) == 2 and len(ai.calls) == 2
    row = result.rows[0]
    assert row.titulo and row.prazo == "2027-01-20" and row.link.startswith("https://www.ufmg.br/")
    assert "Links de edital encontrados: 3" in result.markdown and "Lidos para este relatório: 2" in result.markdown
    assert "2027-01-20" in result.markdown and row.link in result.markdown
    assert "nenhum foi gravado no acervo" in result.markdown


def test_nothing_is_written_to_the_collection_or_the_indexes(scraper):
    antes = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT / "registry").glob("*.json")}
    saidas = sorted(p.name for p in (ROOT / "data").rglob("*.json"))
    _build(scraper, FakeExtractionAI())
    depois = {p: hashlib.sha256(p.read_bytes()).hexdigest() for p in (ROOT / "registry").glob("*.json")}
    assert antes == depois
    assert saidas == sorted(p.name for p in (ROOT / "data").rglob("*.json"))


def test_without_ai_quota_the_report_only_has_titles(scraper):
    result = _build(scraper, FakeExtractionAI(unavailable=True))
    assert len(result.rows) == 3
    assert all(row.prazo == "" and "IA indisponível" in row.estado for row in result.rows)
    assert "prazo não lido (IA indisponível)" in result.markdown


def test_a_closed_deadline_is_shown_as_refused(scraper):
    result = _build(scraper, FakeExtractionAI(deadline="2026-01-10"))
    assert all("prazo encerrado" in row.estado for row in result.rows)


def test_zero_links_gives_an_empty_report(scraper):
    transform = EditalNormalizer(extraction_service=FakeExtractionAI(), today=TODAY)
    result = report.build(scraper, "<html><body>nada</body></html>", transform, today=TODAY, max_items=3,
                          fetch_document=lambda url: (b"%PDF", None, ""))
    assert result.total_links == 0 and result.rows == []
