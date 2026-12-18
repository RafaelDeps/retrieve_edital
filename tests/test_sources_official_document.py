"""As fontes sinalizam se leram o documento oficial (spec 023, US2)."""

from pathlib import Path

from src.components.sources.comunidade_source import build_raw_from_link
from src.components.sources.edital_page_reader import FetchedLink
from tests.pdf_builder import text_pdf

FIXTURES = Path(__file__).parent / "fixtures"
NOTICIA = "https://www.ufmg.br/prpq/noticia/chamada-cnpq-mir-no-23-2026-programa-lelia-gonzalez-de-fomento-a-pesquisa/"
PAGINA = "https://www.exemplo.edu.br/editais/edital-3-2026/"
PDF = "https://www.exemplo.edu.br/files/edital-3-2026.pdf"


def _fetch(pages, pdf=None):
    def fetch(url):
        if url in pages:
            return FetchedLink(html=pages[url], title="Edital", final_url=url)
        if pdf and url == PDF:
            return FetchedLink(content=pdf, final_url=url)
        raise ConnectionError("fora")
    return fetch


def test_a_news_page_without_the_edital_pdf_is_not_official():
    html = (FIXTURES / "fontes_comunidade" / "noticia.html").read_text(encoding="utf-8")
    raw, reason, _ = build_raw_from_link(NOTICIA, _fetch({NOTICIA: html}), "UFMG", "")
    assert raw is not None, reason
    assert raw.official_document is False


def test_a_page_that_leads_to_the_edital_pdf_is_official():
    html = f'<html><body><main><h1>Edital 3/2026</h1><a href="{PDF}">Edital 3/2026 (PDF)</a></main></body></html>'
    pdf = text_pdf("EDITAL Nº 3/2026. Inscrições até 10/03/2027. Apoio a projetos de pesquisa.")
    raw, reason, _ = build_raw_from_link(PAGINA, _fetch({PAGINA: html}, pdf), "UFMG", "")
    assert raw is not None, reason
    assert raw.official_document is True


def test_a_direct_pdf_link_is_official():
    pdf = text_pdf("EDITAL Nº 3/2026. Inscrições até 10/03/2027. Apoio a projetos de pesquisa.")
    raw, reason, _ = build_raw_from_link(PDF, _fetch({}, pdf), "UFMG", "")
    assert raw is not None, reason
    assert raw.official_document is True


def test_mcti_marks_page_readings_as_not_official():
    from src.components.sources import mcti_source as m
    from datetime import date

    noticia = m.NoticiaMCTI(url="https://www.gov.br/mcti/n", titulo="Embrapii lança edital", data=date(2026, 12, 1),
                            chapeu="EDITAL", linha_fina="Chamada aberta")
    link = m.LinkDeEdital(url="https://embrapii.org.br/chamada-03/", titulo="Chamada 03/2026", tipo=m.KIND_PAGE,
                          download="", executor="")
    source = m.MctiSource(today=date(2026, 12, 17), environ={})
    page = source._raw(noticia, link, [], "", "texto", "", "página", None)
    document = source._raw(noticia, link, [], "", "texto", "", "documento", None)
    assert page.official_document is False and document.official_document is True
