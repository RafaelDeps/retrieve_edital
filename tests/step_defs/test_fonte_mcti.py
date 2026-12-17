"""
MCTI como fonte própria (spec 021).

Páginas reais do site do MCTI e de parceiros salvas em 17/12/2026
(`tests/fixtures/mcti/LEIAME.md`). Nada abre rede: o gov.br vem de um
`FakeGovBr`, o resto de um `fetch_external` falso, e os PDFs viram o texto salvo.
"""

import functools
import json
from datetime import date
from pathlib import Path

import pytest
import requests
from pytest_bdd import given, parsers, scenarios, then, when

from src.components.sinks.json_sink import LocalJSONSink
from src.components.sources import mcti_source as m
from src.components.sources.edital_page_reader import FetchedLink
from src.components.sources.govbr_fetcher import FetchedDocument
from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.extraction_prompts import map_to_domain
from src.flows import ingest_mcti_flow

scenarios("../../docs/features/fonte_mcti.feature")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "mcti"
TODAY = date(2026, 12, 17)
NEWS = "https://www.gov.br/mcti/pt-br/acompanhe-o-mcti/noticias/"
NEWS_FILES = {
    "2026/12/cnpq-investe-r-3-milhoes-contra-violencia-de-genero": "cnpq_violencia_genero",
    "2026/12/mcti-anuncia-r-1-1-bilhao-para-infraestrutura-de-pesquisa-no-brasil": "infraestrutura_sem_link",
    "2026/11/embrapii-lanca-edital-de-ate-r-81-milhoes-para-apoiar-tecnologias-de-baixo-carbono-nos-setores-de-aco-e-cimento": "embrapii_aco_cimento",
    "2026/07-10-julho-outubro/inma-abre-inscricoes-para-20-bolsas-de-pesquisa-sobre-a-mata-atlantica": "inma_bolsas",
    "2026/07-10-julho-outubro/programa-granioter-acelera-2026-recebe-inscricoes-ate-30-de-agosto": "granioter_drive",
    "2026/07-10-julho-outubro/cooperacao-brasil-noruega-seleciona-projetos-em-energia-petroleo-offshore-e-transporte-maritimo-verde": "eureka_noruega",
    "2026/04/mcti-abre-edital-de-r-50-milhoes-para-fortalecer-a-rede-nacional-de-metodos-alternativos": "cnpq_mcti_11_2026",
    "2026/04/edital-de-r-300-milhoes-apoia-empresas-no-desenvolvimento-de-tecnologias-digitais-avancadas": "finep_300_milhoes",
}
INMA_PAGE = "https://www.gov.br/inma/pt-br/acesso-a-informacao/editais-inma-2026"
EMBRAPII_PAGE = ("https://embrapii.org.br/chamadas-publicas/chamada-interna-no-03-para-projetos-de-alto-impacto-"
                 "em-descarbonizacao-do-setor-de-aco-e-cimento-giz/")
DRIVE_ID = "1W11h5dleqyV211i8hiT1nHS6KHKg2SX-"


@functools.lru_cache(maxsize=None)
def _read(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeGovBr:
    """O `GovBrFetcher` servindo as fixtures; anota cada endereço aberto."""

    def __init__(self, env):
        self.env, self.opened, self.documents = env, [], []

    def get_html(self, url, listing=False):
        self.opened.append(url)
        if self.env.down:
            raise requests.ConnectionError("gov.br fora do ar")
        if url.split("?")[0] == m.MCTI_NEWS_URL:
            index = int(url.split("=")[-1]) // m.PAGE_SIZE if "b_start" in url else 0
            pages = self.env.listing_pages
            return pages[index] if index < len(pages) else "<html><body></body></html>"
        if url == INMA_PAGE:
            return _read("documentos/inma_editais_2026.html")
        key = url[len(NEWS):] if url.startswith(NEWS) else ""
        if key in self.env.news_overrides:
            return self.env.news_overrides[key]
        if key in NEWS_FILES:
            return _read(NEWS_FILES[key] + ".html")
        if self.env.unknown_news_empty and url.startswith(NEWS):
            return "<html><body><div id='content-core'><p>Notícia sem links.</p></div></body></html>"
        raise requests.HTTPError(f"404 {url}")

    def get_document(self, url):
        self.documents.append(url)
        if self.env.down:
            raise requests.ConnectionError("gov.br fora do ar")
        return FetchedDocument(content=b"%PDF-1.4 " + url.encode())


class Env:
    def __init__(self, tmp_path, monkeypatch, caplog):
        self.tmp, self.monkeypatch, self.caplog = tmp_path, monkeypatch, caplog
        self.listing_pages, self.news_overrides = [], {}
        self.environ = {"MCTI_JANELA_MESES": "9"}
        self.processed = set()
        self.down = self.drive_down = self.unknown_news_empty = False
        self.external = []
        self.govbr = FakeGovBr(self)
        self.source, self.read_items = None, []

    def fetch_external(self, url):
        self.external.append(url)
        if url.startswith(EMBRAPII_PAGE.rstrip("/")):
            return FetchedLink(html=_read("documentos/embrapii_chamada_03.html"), final_url=EMBRAPII_PAGE)
        if "storage.googleapis.com/uploads-site-embrapii" in url:
            return FetchedLink(content=b"%PDF-1.4 embrapii", final_url=url)
        if url.startswith("https://drive.google.com/uc?"):
            if self.drive_down:
                raise requests.ConnectionError("drive fora do ar")
            return FetchedLink(content=b"%PDF-1.4 granioter", final_url=url)
        raise requests.HTTPError(f"404 {url}")

    @staticmethod
    def pdf_to_text(content):
        if b"embrapii" in content:
            return _read("documentos/embrapii_03.txt")
        if b"granioter" in content:
            return _read("documentos/granioter.txt")
        return "EDITAL PROINFRA 2026. Inscrições até 30/01/2027."

    def make_source(self, processed=None):
        return m.MctiSource(
            processed_urls=set(self.processed if processed is None else processed), today=TODAY,
            fetcher=self.govbr, fetch_external=self.fetch_external, pdf_to_text=self.pdf_to_text,
            environ=self.environ,
        )


@pytest.fixture
def env(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO")
    # O texto pequeno das fixtures não pode cair na leitura visual de verdade.
    monkeypatch.setattr("src.components.transforms.visual_reading.candidate", lambda *args, **kwargs: None)
    # A leitura de página (spec 016) usa o pdfplumber direto: aqui ele lê o texto salvo.
    monkeypatch.setattr("src.components.transforms.extraction_prompts.extract_text_with_pdfplumber", Env.pdf_to_text)
    return Env(tmp_path, monkeypatch, caplog)


def _title_url(title):
    for key, name in NEWS_FILES.items():
        html = _read(name + ".html")
        if title in html:
            return NEWS + key
    raise AssertionError(title)


# ---- Given -------------------------------------------------------------------------------------


@given("the real MCTI listing pages")
def real_listing(env):
    env.listing_pages = [_read("listagem_0.html"), _read("listagem_360.html"), _read("listagem_390.html")]
    env.environ = {}
    env.unknown_news_empty = True  # as notícias reais dessas páginas não estão salvas


@given("the sample MCTI listing")
def sample_listing(env):
    env.listing_pages = [_read("listagem_amostra.html")]


@given(parsers.parse("MCTI_JANELA_MESES is {value:d}"))
def window_env(env, value):
    env.environ["MCTI_JANELA_MESES"] = str(value)


@given(parsers.parse("MCTI_MAX_EDITAIS is {value:d}"))
def cap_env(env, value):
    env.environ["MCTI_MAX_EDITAIS"] = str(value)


@given("an MCTI listing page without news items")
def empty_listing(env):
    env.listing_pages = ["<html><body><main><p>Página em manutenção</p></main></body></html>"]


@given("the MCTI site is down")
def site_down(env):
    env.down = True


@given("the Granioter document was already processed")
def granioter_processed(env):
    env.processed.add(f"https://drive.google.com/file/d/{DRIVE_ID}/view?pli=1")


@given("the CNPq/MCTI 11/2026 news is in the rejection index")
def cnpq_rejected(env):
    env.processed.add(NEWS + "2026/04/mcti-abre-edital-de-r-50-milhoes-para-fortalecer-a-rede-nacional-de-metodos-alternativos")


@given(parsers.parse('the infrastructure news now links to "{url}"'))
def infra_with_link(env, url):
    key = "2026/12/mcti-anuncia-r-1-1-bilhao-para-infraestrutura-de-pesquisa-no-brasil"
    html = _read(NEWS_FILES[key] + ".html")
    marker = 'id="content-core"'
    assert marker in html
    start = html.index(">", html.index(marker)) + 1
    env.news_overrides[key] = html[:start] + f'<p><a href="{url}">Edital Pró-Infra 2026</a></p>' + html[start:]


@given("the Google Drive is down")
def drive_down(env):
    env.drive_down = True


@given("the collection already has the Granioter Acelera 2026 call from another source")
def collection_has_granioter(env):
    env.output, env.archive = env.tmp / "output", env.tmp / "arquivo"
    env.output.mkdir()
    env.archive.mkdir()
    existing = {
        "nome": "CHAMADA PARA INSCRIÇÃO DE EQUIPES PARA O GRANIOTER ACELERA 2026",
        "descrição": "Pré-aceleração de projetos inovadores do CDTN.", "orgão_fomento": "MCTI",
        "categoria": "inovação", "status": "aberto", "data_abertura": "2026-08-01",
        "data_encerramento": "2026-12-30", "cronograma": [{"evento": "Inscrições", "data": "2026-12-30"}],
        "tags": ["inovação"], "link": "https://www.gov.br/cdtn/granioter", "fonte_key": "comunidade",
    }
    (env.output / "granioter_acelera_2026.json").write_text(json.dumps(existing, ensure_ascii=False), encoding="utf-8")


# ---- When --------------------------------------------------------------------------------------


@when("the MCTI source reads the news")
def reads(env):
    env.source = env.make_source()
    env.read_items = env.source.read()


class GranioterAI:
    """Lê o Granioter como o mesmo edital que já está no acervo; o resto, sem prazo."""

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        if "GRANIOTER" in text:
            return map_to_domain({
                "nome": "CHAMADA PARA INSCRIÇÃO DE EQUIPES PARA O GRANIOTER ACELERA 2026",
                "descrição": "Pré-aceleração de projetos inovadores.", "orgão_fomento": "MCTI",
                "categoria": "inovação", "status": "aberto", "data_abertura": "2026-08-01",
                "data_encerramento": "2026-12-30", "cronograma": [{"evento": "Inscrições", "data": "2026-12-30"}],
                "tags": ["inovação"],
            })
        return map_to_domain({
            "nome": "Chamada Interna 03/2026 Embrapii", "descrição": "Descarbonização.", "orgão_fomento": "MCTI",
            "categoria": "inovação", "status": "aberto", "data_abertura": "2026-12-16",
            "data_encerramento": "2027-02-27", "cronograma": [{"evento": "Propostas", "data": "2027-02-27"}],
            "tags": ["inovação"],
        })

    def extract_from_pdf(self, pdf_bytes, filename, check_theme=False):
        raise AssertionError("a fonte entrega texto")

    def classify_document_titles(self, titles):
        return {}

    def categorize_finep_by_description(self, description):
        return ""

    def read_eligibility(self, text, filename, finep=False):
        return {}


@when("the MCTI flow runs with the AI reading the documents")
def flow_runs(env):
    index = env.tmp / "processed.json"
    from src import rejection_store
    # Os índices ficam no tmp: o índice de recusados real não pode mudar.
    for name in ("record", "get_active_keys", "get_active_reasons"):
        env.monkeypatch.setattr(rejection_store, name, functools.partial(
            getattr(rejection_store, name), path=str(env.tmp / "rejected.json")))
    ingest_mcti_flow.run_pipeline(
        source=env.make_source(),
        transform=EditalNormalizer(extraction_service=GranioterAI(), today=TODAY),
        sink=LocalJSONSink(str(env.output), archive_dir=str(env.archive)),
        processed_index_path=str(index),
        today=TODAY,
    )


# ---- Then --------------------------------------------------------------------------------------


def _listing_pages_opened(env):
    return [u for u in env.govbr.opened if u.split("?")[0] == m.MCTI_NEWS_URL]


@then(parsers.parse("{count:d} listing pages were opened"))
def pages_opened(env, count):
    assert len(_listing_pages_opened(env)) == count


@then(parsers.parse('the summary line says "{text}"'))
def summary_line(env, text):
    assert text in env.source.stats.line()


@then(parsers.parse('the news "{title}" was not opened'))
def not_opened(env, title):
    assert all(title not in _read(NEWS_FILES[u[len(NEWS):]] + ".html") for u in env.govbr.opened if u[len(NEWS):] in NEWS_FILES)


@then(parsers.parse('the news "{title}" was opened'))
def opened(env, title):
    assert _title_url(title) in env.govbr.opened


@then(parsers.parse("nothing is read and the listing count is {count:d}"))
def nothing_read(env, count):
    assert env.read_items == [] and env.source.last_listing_count == count


@then(parsers.parse('the log says "{text}"'))
def log_says(env, text):
    assert text in env.caplog.text


def _edital_from(env, fragment):
    found = [item for item in env.read_items if fragment in item.url]
    return found[0] if found else None


@then(parsers.parse('an MCTI edital comes from "{fragment}"'))
def edital_from(env, fragment):
    env.last = _edital_from(env, fragment)
    assert env.last is not None, [i.url for i in env.read_items]


@then(parsers.parse('no MCTI edital comes from "{fragment}"'))
def no_edital_from(env, fragment):
    assert _edital_from(env, fragment) is None


@then(parsers.parse('that edital has the agency "{agency}" and the text "{text}"'))
def edital_agency_text(env, agency, text):
    assert env.last.raw_agency == agency
    assert text in (env.last.pdf_text or "")
    assert not env.last.read_failure


@then(parsers.parse('that edital lists the attachment "{fragment}"'))
def lists_attachment(env, fragment):
    assert any(fragment in a["link"] for a in env.last.raw_anexos or [])


@then(parsers.parse('the document was downloaded from "{url}"'))
def downloaded_from(env, url):
    assert url in env.external


@then(parsers.parse("{count:d} MCTI editais are read"))
def editais_read(env, count):
    assert len(env.read_items) == count


@then(parsers.parse('the news "{title}" is skipped as "{reason}"'))
def skipped_as(env, title, reason):
    assert env.source.rejections.get(_title_url(title)) == reason


@then(parsers.parse('no document was downloaded from "{first}" or "{second}"'))
def nothing_downloaded(env, first, second):
    urls = env.govbr.documents + env.external
    assert not [u for u in urls if first in u or second in u]


@then(parsers.parse('the news "{title}" is not in the rejection index'))
def not_rejected(env, title):
    assert _title_url(title) not in env.source.rejections


@then(parsers.parse('the edital from "{fragment}" has the read failure "{failure}"'))
def read_failure(env, fragment, failure):
    item = _edital_from(env, fragment)
    assert item is not None and item.read_failure == failure


@then("after the transform no MCTI edital is published as continuous flow")
def no_continuous(env):
    normalizer = EditalNormalizer(extraction_service=GranioterAI(), today=TODAY)
    failed = [item for item in env.read_items if item.read_failure]
    assert failed
    for item in failed:
        try:
            domain = normalizer.process(item)
        except Exception:
            continue  # recusado: nada é publicado
        assert domain is None or ((domain.modalidade or "") != "fluxo-contínuo" and (domain.status or "") != "aberto")


@then("the new MCTI editais are saved with the source key mcti")
def saved_with_key(env):
    saved = [json.loads(p.read_text(encoding="utf-8")) for p in env.output.glob("*.json")]
    mcti = [d for d in saved if "embrapii" in (d.get("link") or "")]
    assert mcti and all(d["fonte_key"] == "mcti" for d in mcti)


@then("the Granioter call is still a single file in the collection")
def single_granioter(env):
    files = [p for p in env.output.glob("*.json") if "granioter" in p.read_text(encoding="utf-8").lower()]
    assert len(files) == 1, [p.name for p in files]
