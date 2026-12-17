"""Fonte confiável que roda os scrapers indicados (spec 022): o código gerado só acha os links."""

import sys
from datetime import date
from pathlib import Path

import pytest
import requests

from src import indicadas_store as store
from src.components.sources.indicada_source import IndicadaSource
from src.indicadas import discovery

FIXTURES = Path(__file__).parent / "fixtures" / "indicadas"
PAGINA = "https://www.ufmg.br/prpq/editais/"
PAGINA_2 = "https://www.ufmg.br/prpq/editais/page/2/"
TODAY = date(2026, 12, 17)


def _page(name):
    return (FIXTURES / "paginas" / name).read_text(encoding="utf-8")


@pytest.fixture
def scraper():
    return discovery.discover(str(FIXTURES / "exemplo")).scrapers[0]


class Rede:
    def __init__(self, pages=None, down=()):
        self.pages = {PAGINA: _page("lista_paginada.html"), PAGINA_2: _page("lista_paginada_p2.html"), **(pages or {})}
        self.down = set(down)
        self.fetched = []
        self.documents = []

    def html(self, url):
        self.fetched.append(url)
        if url in self.down or url not in self.pages:
            raise requests.ConnectionError("fora do ar")
        return self.pages[url]

    def document(self, url):
        self.documents.append(url)
        return b"%PDF-1.4 falso", None, ""


def _source(scraper, rede=None, **kw):
    rede = rede or Rede()
    options = dict(fetch_html=rede.html, fetch_document=rede.document, known_links=lambda: set(),
                   use_browser=False, today=TODAY, max_pages=2)
    options.update(kw)
    return IndicadaSource([scraper], **options), rede


def test_the_scraper_function_replaces_the_generic_link_finder(scraper):
    source, rede = _source(scraper)
    raws = source.read()
    names = {r.url.rsplit("/", 1)[-1] for r in raws}
    assert {"Edital-08_2026-PROBIC.docx.pdf", "Edital-09_2026-PIC-JR-FAPEMIG.docx.pdf"} <= names
    assert rede.fetched[0] == PAGINA


def test_follows_the_next_page_declared_by_the_scraper_up_to_the_cap(scraper):
    source, rede = _source(scraper, max_pages=1)
    source.read()
    assert rede.fetched == [PAGINA, PAGINA_2]
    source, rede = _source(scraper, max_pages=0)
    source.read()
    assert rede.fetched == [PAGINA]


def test_known_and_seen_links_are_not_read_again(scraper):
    source, rede = _source(scraper, max_pages=0)
    link = source._links_of_page(scraper, PAGINA, _page("lista_paginada.html"))[0]["url"]
    source, rede = _source(scraper, max_pages=0, known_links=lambda: {link}, seen={"https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf"})
    urls = [r.url for r in source.read()]
    assert link not in urls
    assert all("PROBIC" not in u for u in urls)


def test_caps_per_source_and_per_run(scraper):
    source, _ = _source(scraper, max_pages=0, max_links_per_source=2)
    assert len(source.read()) == 2 and source.deferred_by_cap >= 1
    source, _ = _source(scraper, max_pages=0, max_links_per_source=5, max_links_per_run=1)
    assert len(source.read()) == 1 and scraper.fonte_key in source.starved


def test_the_raw_edital_carries_the_source_identity_and_the_community_origin(scraper):
    source, _ = _source(scraper, max_pages=0)
    raw = source.read()[0]
    assert raw.raw_fonte_key == "exemplo_instituto"
    assert raw.raw_ambito_geografico == "institucional"
    assert raw.community["orgao"] == "UFMG PRPq"
    assert raw.community_source == {
        "dominio": "www.ufmg.br", "instituicao": "UFMG PRPq", "pagina_editais": PAGINA,
    }
    assert source.health[scraper.fonte_key] == (True, "")


def test_network_error_on_the_first_page_is_a_health_failure(scraper):
    source, _ = _source(scraper, Rede(down={PAGINA}))
    assert source.read() == []
    ok, error = source.health[scraper.fonte_key]
    assert not ok and error.startswith("rede: ")
    assert source.failed_sources() == "www.ufmg.br:rede"


def test_empty_list_is_reported_as_empty(scraper):
    source, _ = _source(scraper, Rede(pages={PAGINA: "<html><body><a href='/x'>menu</a></body></html>"}))
    assert source.read() == []
    assert source.health[scraper.fonte_key] == (False, store.ERROR_EMPTY)
    assert source.failed_sources() == "www.ufmg.br:vazia"


def test_an_error_in_the_scraper_is_reported_as_such(scraper, tmp_path):
    ruim = tmp_path / "ruim_site.py"
    ruim.write_text(
        'NOME = "R"\nFONTE_KEY = "ruim_site"\nORGAO = "R"\nAMBITO = "nacional"\nPAGINA = "https://www.ufmg.br/prpq/editais/"\n'
        "def extrair_links(html, url):\n    return 1 / 0\n", encoding="utf-8")
    ruim_scraper = discovery.discover(str(tmp_path)).scrapers[0]
    source, _ = _source(ruim_scraper)
    assert source.read() == []
    ok, error = source.health["ruim_site"]
    assert not ok and error.startswith(store.ERROR_SCRAPER_PREFIX) and "ZeroDivisionError" in error
    assert source.failed_sources() == "www.ufmg.br:erro"


def test_static_page_without_links_tries_the_browser(scraper):
    vazia = "<html><body><a href='/x'>menu</a></body></html>"
    rede = Rede(pages={PAGINA: vazia})
    source, _ = _source(scraper, rede, use_browser=True, render_html=lambda url: _page("lista_paginada.html"), max_pages=0)
    assert len(source.read()) >= 3
    source, _ = _source(scraper, rede, use_browser=False, max_pages=0)
    assert source.read() == []


def test_the_scraper_file_is_never_imported_in_the_main_process(scraper):
    source, _ = _source(scraper, max_pages=0)
    source.read()
    assert not any(name.startswith("scraper_indicado") or name == "exemplo_instituto" for name in sys.modules)


def test_documents_that_do_not_open_are_short_rejections(scraper):
    def sem_documento(url):
        raise requests.ConnectionError("fora")

    source, _ = _source(scraper, max_pages=0, fetch_document=sem_documento)
    assert source.read() == []
    assert source.rejections_short and not source.rejections


def test_last_listing_count_sums_the_links_found(scraper):
    source, _ = _source(scraper)
    source.read()
    assert source.last_listing_count >= 3
