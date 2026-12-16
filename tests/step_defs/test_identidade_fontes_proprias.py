"""
Identidade e estado dos editais das fontes próprias (spec 019).

Casos reais de 16/12/2026: acervo copiado em tests/fixtures/identidade_fontes/
(nomes de arquivo reais), itens da API da FINEP e do dataset do Horizon. Nada
abre rede: FAPES com página simulada, FINEP com cliente de API falso, Horizon
com o dataset em memória.
"""

import json
import re
import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from src.components.sinks.json_sink import LocalJSONSink
from src.components.sources.fapes_source import FapesSource
from src.components.sources.finep_source import CONTINUOUS_FLOW_MODALITY, FinepSource
from src.flows.common import cleanup_source
from tests.step_defs.test_horizon_source import build_item, build_source

scenarios("../../docs/features/identidade_fontes_proprias.feature")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "identidade_fontes"
FAPES_BASE = "https://fapes.es.gov.br/media/Editais/"


class Env:
    def __init__(self, tmp_path, caplog):
        self.tmp, self.caplog = tmp_path, caplog
        self.processed = set()
        self.read_items = []
        self.cleanups = []
        self.finep_items = []
        self.horizon_items = []


@pytest.fixture
def env(tmp_path, caplog):
    caplog.set_level("INFO")
    return Env(tmp_path, caplog)


# ---- FAPES (US1) ------------------------------------------------------------------------------


def _anchor(text, href):
    anchor = MagicMock()
    anchor.text_content.return_value = text
    anchor.get_attribute.return_value = href
    return anchor


def _fapes_page(pdf_url):
    title = MagicMock()
    title.count.return_value = 1
    title.text_content.return_value = "EDITAL FAPES Nº 28/2026 - ELAS INOVAM"
    block = MagicMock()

    def block_locator(selector):
        found = MagicMock()
        if selector == "a":
            found.all.return_value = [_anchor("Edital nº 28/2026", pdf_url)]
        else:
            found.first = title
        return found

    block.locator.side_effect = block_locator
    no_next = MagicMock()
    no_next.count.return_value = 0

    def page_locator(selector):
        found = MagicMock()
        if selector.startswith("div.accordion-item"):
            found.all.return_value = [block]
        else:
            found.first = no_next
            found.all.return_value = []
        return found

    page = MagicMock()
    page.locator.side_effect = page_locator
    return page


@given(parsers.parse('the FAPES edital "{path}" was already collected'))
def fapes_collected(env, path):
    env.processed.add(FAPES_BASE + path)


@when(parsers.parse('the FAPES page lists "{path}"'))
def fapes_lists(env, path):
    page = _fapes_page(FAPES_BASE + path)
    with patch("src.components.sources.fapes_source.sync_playwright") as playwright, \
            patch.object(FapesSource, "_download_pdf", return_value=b"%PDF-1.4"):
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        browser.new_page.return_value = page
        source = FapesSource(processed_urls=set(env.processed), classifier=MagicMock(classify_document_titles=lambda t: {}))
        source.start_urls = ["https://fapes.es.gov.br/inovacao"]
        env.read_items = source.read()


@then("no FAPES document is read")
def fapes_none(env):
    assert env.read_items == []


@then(parsers.parse("{count:d} FAPES document is read"))
def fapes_count(env, count):
    assert len(env.read_items) == count


# ---- Horizon (US2) ----------------------------------------------------------------------------


@given(parsers.parse('the Horizon dataset has the topics "{codes}"'))
def horizon_topics(env, codes):
    env.horizon_items = [build_item(identifier=code.strip(), title=f"Topic {code.strip()}") for code in codes.split(",")]


@when("the Horizon source reads the dataset")
def horizon_reads(env):
    source, _ = build_source(env.horizon_items)
    env.read_items = source.read()


@then(parsers.parse('the Horizon source returns "{code}"'))
def horizon_returns(env, code):
    assert [item.url.rsplit("/", 1)[-1] for item in env.read_items] == [code]


@given("a copy of the real collection")
def real_copy(env):
    shutil.copytree(FIXTURES / "acervo", env.tmp / "acervo")
    env.output, env.archive = env.tmp / "acervo" / "output", env.tmp / "acervo" / "arquivo"
    env.before = _files(env)


def _files(env):
    return {p.relative_to(env.tmp / "acervo").as_posix() for p in (env.tmp / "acervo").rglob("*.json")}


def _sink(env):
    return LocalJSONSink(str(env.output), archive_dir=str(env.archive))


@when("the Horizon cleanup runs")
def horizon_cleanup(env):
    env.cleanups = [cleanup_source("horizon", _sink(env))]


@then("3 Horizon pairs became one file, keeping the code with the year")
def horizon_pairs(env):
    for prefix in ("advanced_materials_for_miniaturised", "biotechnology_for_healthy_ageing", "deeprap_deep_reasoning"):
        files = list(env.archive.glob(prefix + "*.json"))
        assert len(files) == 1, files
        assert "-2026-PATHFINDER" in json.loads(files[0].read_text(encoding="utf-8"))["link"]


@then(parsers.parse('the file "{name}" is closed'))
def file_closed(env, name):
    assert json.loads((env.output / f"{name}.json").read_text(encoding="utf-8"))["status"] == "encerrado"


@then("the ERA Fellowships 2026 and 2027 files are still there")
def era_kept(env):
    assert (env.output / "era_fellowships.json").exists() and (env.archive / "era_fellowships.json").exists()


@then("the Space Critical EEE Components files are still there")
def space_kept(env):
    names = {p for p in env.before if "space_critical_eee" in p}
    assert names and names <= _files(env)


# ---- FINEP (US3) ------------------------------------------------------------------------------


class FinepApi:
    def __init__(self, items, documentos):
        self.items, self.documentos = items, documentos

    def iter_items(self, path, params=None, page_size=100, max_pages=None):
        return iter(self.items)

    def get_json(self, path, params=None):
        chamada = path.split("/")[-2]
        return {"items": self.documentos.get(chamada, [])}

    def download(self, url):
        return b"%PDF-1.4"


def _finep_fixture():
    return json.loads((FIXTURES / "finep_itens.json").read_text(encoding="utf-8"))


@given("the FINEP API returns the calls 721708 and 721681")
def finep_both(env):
    data = _finep_fixture()
    env.finep = FinepApi(data["itens"], data["documentos"])


@given("the FINEP API returns only the call 721708")
def finep_one(env):
    data = _finep_fixture()
    env.finep = FinepApi([item for item in data["itens"] if item["id"] == 721708], data["documentos"])


@when("the FINEP source reads the API")
def finep_reads(env):
    source = FinepSource(reference_year=2026, api_client=env.finep, pdf_to_text=lambda content: "EDITAL 2017")
    env.read_items = source.read()


@then(parsers.parse("the FINEP source returns only the call {chamada:d}"))
def finep_returns(env, chamada):
    assert [item.url.rsplit("/", 1)[-1] for item in env.read_items] == [str(chamada)]


@then("no FINEP call is declared continuous flow")
def finep_no_continuous(env):
    assert all(item.raw_modalidade != CONTINUOUS_FLOW_MODALITY for item in env.read_items)


@then(parsers.parse("the FINEP call {chamada:d} is declared continuous flow"))
def finep_continuous(env, chamada):
    assert env.read_items[0].raw_modalidade == CONTINUOUS_FLOW_MODALITY


# ---- Limpeza (US4) ----------------------------------------------------------------------------


@when(parsers.parse('the cleanup runs for "{sources}"'))
def cleanup_runs(env, sources):
    env.cleanups = [cleanup_source(key.strip(), _sink(env)) for key in sources.split(",")]


@then(parsers.parse("{count:d} corrections were logged"))
def corrections(env, count):
    assert sum(env.cleanups) == count


@then(parsers.parse("the collection has {count:d} files less"))
def files_less(env, count):
    assert len(env.before) - len(_files(env)) == count


@then("each FAPES edital 10, 28 and 29/2026 has one file with the plain name")
def fapes_plain(env):
    for prefix in ("edital_fapes_nº_102026", "edital_fapes_nº_282026", "edital_fapes_nº_292026"):
        files = list(env.output.glob(prefix + "*.json"))
        assert len(files) == 1 and not re.search(r"_[0-9a-f]{6}$", files[0].stem), files


@then("the FINEP call 721681 kept the plain name and is closed")
def finep_kept(env):
    data = json.loads((env.output / "programa_de_investimento_em_startups_inovadoras_2ª_rodada.json").read_text(encoding="utf-8"))
    assert data["link"].endswith("/721681") and data["status"] == "encerrado"
