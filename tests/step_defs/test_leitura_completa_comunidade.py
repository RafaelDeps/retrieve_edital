"""
Leitura completa dos editais da comunidade (spec 016).

Uma fonte da comunidade lista a página de um edital; o fluxo diário lê a página,
acha o PDF do edital e o lê com as alterações. Nada abre rede: páginas reais
reduzidas (tests/fixtures/leitura_completa/), PDFs gerados no teste, IA falsa
que guarda o que recebeu, cadastro e índices em tmp_path.
"""

import functools
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlparse

import pytest
import requests
from pytest_bdd import given, parsers, scenarios, then, when

from src import indicadas_store as store
from src import rejection_store
from src.components.sinks.json_sink import LocalJSONSink
from src.components.sources.edital_page_reader import FetchedLink
from src.components.sources.listing_links import candidate_links
from src.components.transforms.edital_normalizer import EditalNormalizer
from tests.fakes.scraper_factory import write_scraper
from src.components.transforms.extraction_prompts import map_to_domain
from src.flows import ingest_indicadas_flow as flow
from tests.pdf_builder import scanned_pdf, text_pdf

scenarios("../../docs/features/leitura_completa_comunidade.feature")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "leitura_completa"
PAGES = {
    "fapesc_66_2025.html": "https://fapesc.sc.gov.br/edital-suplementar-fapesc-n-o-66-2025-programa-horizonte-europa-2026-2027/",
    "fapesp_comunicar_ciencia.html": "https://www.exemplo.edu.br/editais/comunicar-ciencia-2026",
    "pagina_com_retificacao.html": "https://www.exemplo.edu.br/editais/edital-3-2026/",
    "pagina_lista_editais.html": "https://www.exemplo.edu.br/editais/programa-editais-2026/",
}
FAPESC_PDF = "https://fapesc.sc.gov.br/wp-content/uploads/2025/11/documento_do_processo_materializado-3.pdf"
EDITAL_PDF = "https://www.exemplo.edu.br/files/edital-3-2026.pdf"
AMENDMENT_PDF = "https://www.exemplo.edu.br/files/retificacao-1-edital-3-2026.pdf"
# O gerador de PDF de teste não codifica acentos.
EDITAL_TEXT = "EDITAL N 3/2026 Apoio a Grupos de Pesquisa. Inscricoes ate 10/03/2027. " * 20
AMENDMENT_TEXT = "RETIFICACAO N 1 ao Edital 3/2026. Prazo prorrogado para 20/03/2027. " * 10


class FakeAI:
    """Guarda o que recebeu: texto, PDF e documentos para leitura visual."""

    def __init__(self):
        self.calls = []

    def _answer(self):
        n = len(self.calls)
        return map_to_domain({
            "nome": f"Edital de apoio à pesquisa {n}/2026", "descrição": "Apoio a projetos de pesquisa.",
            "orgão_fomento": "", "categoria": "pesquisa", "status": "aberto",
            "data_abertura": "", "data_encerramento": "2027-03-10",
            "cronograma": [{"evento": "Encerramento das inscrições", "data": "2027-03-10"}],
            "tags": ["pesquisa"],
        })

    def extract_from_pdf(self, pdf_bytes, filename, check_theme=False):
        self.calls.append({"pdf": pdf_bytes, "text": "", "visual": []})
        return self._answer()

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        self.calls.append({"pdf": None, "text": text, "visual": list(visual_documents or [])})
        return self._answer()

    def classify_document_titles(self, titles):
        return {}

    def categorize_finep_by_description(self, description):
        return ""

    def read_eligibility(self, text, filename, finep=False):
        return {}


class Env:
    def __init__(self, tmp_path, monkeypatch, capsys, caplog):
        self.tmp, self.capsys, self.caplog = tmp_path, capsys, caplog
        self.store_path = str(tmp_path / "registry" / "fontes_indicadas.json")
        self.scrapers = tmp_path / "indicadas"
        self.scrapers.mkdir()
        self.index = str(tmp_path / "registry" / "processed_editais.json")
        rejected = str(tmp_path / "registry" / "rejected_editais.json")
        self.rejected, self.monkeypatch = rejected, monkeypatch
        self.titles = {}  # link de edital -> título curto
        self.source_links = {}  # listagem -> links de edital dela
        self.runs = []  # downloads de cada execução
        self.listing_fetches = []  # listagens buscadas em cada execução
        self.client = FakeIssues()
        self.output = tmp_path / "data" / "output"
        self.urls = {}  # url -> FetchedLink
        self.downloads = []
        self.ai = FakeAI()
        self.registry = {}
        self._rejection_store = SimpleNamespace(
            record=rejection_store.record,
            get_active_keys=rejection_store.get_active_keys,
            get_active_reasons=rejection_store.get_active_reasons,
        )
        for name in store.DEFAULTS:
            monkeypatch.delenv(name, raising=False)

    def list_page(self, page_url, text="Edital Suplementar 66/2025 de apoio à pesquisa"):
        """Fonte cuja listagem (no mesmo host da página) aponta só para a página do edital."""
        parsed = urlparse(page_url)
        listing = f"{parsed.scheme}://{parsed.netloc}/lista-de-editais/"
        self.urls[listing] = FetchedLink(
            html=f'<html><body><main><a href="{page_url}">{text}</a></main></body></html>',
            final_url=listing,
        )
        write_scraper(self.scrapers, listing, "INSTITUTO EXEMPLO")

    def fetch_html(self, url):
        self.listing_fetches[-1].append(url)
        found = self.urls.get(url)
        if found is None or found.html is None:
            raise requests.ConnectionError("fora do ar")
        return found.html

    def fetch(self, url):
        self.downloads.append(url)
        found = self.urls.get(url)
        if found is None:
            raise requests.ConnectionError("fora do ar")
        return found

    def use_day(self, day):
        """Índice de recusados em tmp_path, com a data da execução."""
        for name in ("record", "get_active_keys", "get_active_reasons"):
            self.monkeypatch.setattr(rejection_store, name, functools.partial(
                getattr(self._rejection_store, name), path=self.rejected, today=day))

    def run(self, day):
        self.use_day(day)
        self.downloads = []
        self.runs.append(self.downloads)
        self.listing_fetches.append([])
        flow.run_pipeline(
            transform=EditalNormalizer(extraction_service=self.ai, today=day),
            sink=LocalJSONSink(str(self.output)),
            registry_path=self.store_path,
            scrapers_dir=str(self.scrapers),
            alerts_client=SimpleNamespace(can_write=False),
            processed_index_path=self.index,
            today=day,
            source_options={
                "fetch_html": self.fetch_html,
                "fetch_document": self.fetch,
                "render_html": lambda url: "",
                "known_links": lambda: set(),
                "use_browser": False,
            },
        )

    def published(self):
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.output.glob("*.json"))]

    def page_call(self):
        """A leitura do link de página (o link de PDF do teste está fora do ar)."""
        assert len(self.ai.calls) == 1, self.ai.calls
        return self.ai.calls[0]


@pytest.fixture
def env(tmp_path, monkeypatch, capsys, caplog):
    caplog.set_level("INFO")
    return Env(tmp_path, monkeypatch, capsys, caplog)


# ---- Given -----------------------------------------------------------------------------


@given(parsers.parse('a community source that lists the edital page "{fixture}"'))
def lists_page(env, fixture):
    url = PAGES[fixture]
    env.urls[url] = FetchedLink(html=(FIXTURES / fixture).read_text(encoding="utf-8"), title="Edital", final_url=url)
    env.list_page(url)


@given("a community source that lists an edital page without documents")
def lists_plain_page(env):
    url = "https://www.exemplo.edu.br/editais/edital-7-2026/"
    env.urls[url] = FetchedLink(
        html="<html><main><h1>Edital 7/2026</h1><p>Inscrições até 10/03/2027.</p></main></html>",
        title="Edital 7/2026", final_url=url,
    )
    env.list_page(url)


@given("the edital PDF of that page is available")
def pdf_available(env):
    env.urls[FAPESC_PDF] = FetchedLink(content=text_pdf(EDITAL_TEXT), final_url=FAPESC_PDF)


@given("the edital PDF of that page is down")
def pdf_down(env):
    env.urls.pop(FAPESC_PDF, None)


@given("the edital PDF of that page is scanned")
def pdf_scanned(env):
    env.urls[FAPESC_PDF] = FetchedLink(content=scanned_pdf(3), final_url=FAPESC_PDF)


@given("the edital PDF and its amendment are available")
def pdf_and_amendment(env):
    env.urls[EDITAL_PDF] = FetchedLink(content=text_pdf(EDITAL_TEXT), final_url=EDITAL_PDF)
    env.urls[AMENDMENT_PDF] = FetchedLink(content=text_pdf(AMENDMENT_TEXT), final_url=AMENDMENT_PDF)


# ---- When -----------------------------------------------------------------------------------


@when(parsers.parse("the community sources flow runs on {day}"))
def runs(env, day):
    env.run(date.fromisoformat(day))


# ---- Then -----------------------------------------------------------------------------------


@then("the AI read the edital PDF together with the page")
def read_pdf_and_page(env):
    text = env.page_call()["text"]
    assert "=== EDITAL ORIGINAL" in text and "Inscricoes ate 10/03/2027" in text
    assert "Fluxo contínuo até 30/06/2028" in text


@then("the AI read the edital and the amendment in a single call")
def read_amendment(env):
    text = env.page_call()["text"]
    assert "10/03/2027" in text and "20/03/2027" in text and "ALTERAÇÃO 1" in text


@then("the AI read only the page text")
def read_page_only(env):
    call = env.page_call()
    assert call["pdf"] is None and "=== EDITAL ORIGINAL" not in call["text"] and call["visual"] == []


@then(parsers.parse('the published edital has {count:d} attachments, the first one being "{title}"'))
def attachments(env, count, title):
    published = [e for e in env.published() if e["fonte_key"] == "comunidade" or e.get("fonte_comunidade")]
    assert len(published) == 1
    assert len(published[0]["anexos"]) == count and published[0]["anexos"][0]["titulo"] == title


@then(parsers.parse("the published edital has {count:d} attachments"))
def attachments_count(env, count):
    published = env.published()
    assert len(published) == 1 and len(published[0]["anexos"] or []) == count


@then("no result, manual or form was downloaded")
def nothing_else_downloaded(env):
    for url in env.downloads:
        assert "Processo-FAPESC" not in url and "Admissibilidade" not in url and "Merito" not in url
        assert "MANUAL" not in url and "Formularios" not in url and "edital-0" not in url


@then(parsers.parse('the log says "{text}"'))
def log_says(env, text):
    assert text in env.caplog.text


@then(parsers.parse("the AI received {count:d} document to read as an image"))
def visual(env, count):
    assert len(env.page_call()["visual"]) == count


# ---- Mais novos primeiro (US2) ------------------------------------------------------------

CRESCENTE_URL = "https://www.exemplo.edu.br/editais/"
SECOND_URL = "https://www.outra.edu.br/editais/"


def _register_listing(env, url, page_html, institution):
    env.urls[url] = FetchedLink(html=page_html, final_url=url)
    env.source_links[url] = [link["url"] for link in candidate_links(page_html, url)]
    for link in candidate_links(page_html, url):
        env.urls[link["url"]] = FetchedLink(content=text_pdf(EDITAL_TEXT), final_url=link["url"])
        env.titles[link["url"]] = link["texto"].split(" –")[0]
    write_scraper(env.scrapers, url, institution)


@given(parsers.parse('a community source whose listing is "{fixture}" with every edital available'))
def ascending_listing(env, fixture):
    _register_listing(env, CRESCENTE_URL, (FIXTURES / fixture).read_text(encoding="utf-8"), "INSTITUTO EXEMPLO")


@given("a second community source with 4 new editais")
def second_source(env):
    items = "".join(f'<li><a href="{SECOND_URL}edital-{i}-2026.pdf">Edital {i}/2026 de pesquisa</a></li>' for i in range(1, 5))
    _register_listing(env, SECOND_URL, f"<html><main><ul>{items}</ul></main></html>", "INSTITUTO B")


@given(parsers.parse("the cap per source is {count:d}"))
def cap_source(env, count):
    env.monkeypatch.setenv(store.MAX_LINKS_PER_SOURCE_ENV, str(count))


@given(parsers.parse("the cap per run is {count:d}"))
def cap_run(env, count):
    env.monkeypatch.setenv(store.MAX_LINKS_PER_RUN_ENV, str(count))


@then(parsers.parse('the editais read were "{titles}"'))
def editais_read(env, titles):
    assert [env.titles[u] for u in env.runs[0] if u in env.titles] == [t.strip() for t in titles.split(",")]


@then(parsers.parse('the editais read on the last run were "{titles}"'))
def editais_read_last(env, titles):
    assert [env.titles[u] for u in env.runs[-1] if u in env.titles] == [t.strip() for t in titles.split(",")]


@then(parsers.parse("{count:d} editais were read"))
def editais_count(env, count):
    assert len([u for u in env.runs[0] if u in env.titles]) == count


@then(parsers.parse("{count:d} links of the listing are in neither index"))
def neither_index(env, count):
    from src.processed_store import get_keys

    processed = set(get_keys("indicadas", path=env.index))
    rejected = set((rejection_store._load(env.rejected).get("indicadas") or {}))
    listing = env.source_links[CRESCENTE_URL]
    assert len([u for u in listing if u not in processed and u not in rejected]) == count


@then("no link of the listing was refused")
def none_refused(env):
    assert not (rejection_store._load(env.rejected).get("indicadas") or {})


@then("the first listing fetched on the last run was the second source")
def first_listing(env):
    assert env.listing_fetches[-1][0] == SECOND_URL


# ---- Indicação avulsa (US3) ----------------------------------------------------------------


class FakeIssues:
    can_reply = True

    def __init__(self):
        self.issues, self.comments, self.closed = [], [], []

    def list_open(self):
        return [issue for issue in self.issues if issue["number"] not in self.closed]

    def comment(self, number, text):
        self.comments.append((number, text))

    def close(self, number):
        self.closed.append(number)


def _suggestion(link):
    body = (
        f"### Link oficial do edital\n\n{link}\n\n### Órgão de fomento / Instituição\n\nFAPESC\n\n"
        "### Prazo de encerramento (opcional)\n\n_No response_\n\n### Observações (opcional)\n\n_No response_"
    )
    return {"number": 40, "title": "[Indicação] Edital", "body": body, "labels": [], "state": "OPEN"}


@given(parsers.parse('the portal has a suggestion pointing to the edital page "{fixture}"'))
def suggestion_page(env, fixture):
    url = PAGES[fixture]
    env.urls[url] = FetchedLink(html=(FIXTURES / fixture).read_text(encoding="utf-8"), title="Edital", final_url=url)
    env.client.issues.append(_suggestion(url))


@given("the portal has a suggestion pointing directly to the edital PDF")
def suggestion_pdf(env):
    env.urls[FAPESC_PDF] = FetchedLink(content=text_pdf(EDITAL_TEXT), final_url=FAPESC_PDF)
    env.client.issues.append(_suggestion(FAPESC_PDF))


@when(parsers.parse("the community flow runs on {day}"))
def community_runs(env, day):
    from src.components.sources.comunidade_source import ComunidadeSource
    from src.flows import ingest_comunidade_flow

    today = date.fromisoformat(day)
    env.use_day(today)
    env.downloads = []
    env.runs.append(env.downloads)
    source = ComunidadeSource(client=env.client, fetch=env.fetch, known_links=lambda: set())
    ingest_comunidade_flow.run_pipeline(
        source=source,
        transform=EditalNormalizer(extraction_service=env.ai, today=today),
        sink=LocalJSONSink(str(env.output)),
        client=env.client,
        processed_index_path=env.index,
        registry_path=env.store_path,
        fetch_html=lambda url: (_ for _ in ()).throw(requests.ConnectionError("sem rede")),
        today=today,
    )


@then("the AI read the PDF file")
def read_pdf_file(env):
    call = env.page_call()
    assert call["pdf"] is not None and call["text"] == ""


@then(parsers.parse('the suggestion is answered with "{text}"'))
def answered(env, text):
    assert any(text in comment for _, comment in env.client.comments), env.client.comments
