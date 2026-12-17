"""
Scrapers indicados e aprovados (spec 022): leitura diária com as regras de sempre e manutenção por PR.

O acervo de teste (tests/fixtures/duplicatas/acervo) é copiado para tmp_path. O scraper é um arquivo na
pasta de scrapers do teste; páginas e documentos, IA, API de PRs e issues são falsos; registro, índices e
saída ficam em tmp_path. Nada abre rede.
"""

import functools
import json
import re
import shutil
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from pytest_bdd import given, parsers, scenarios, then, when

from src import indicadas_store as store
from src import rejection_store
from src.components.sinks.json_sink import LocalJSONSink
from src.components.sources.edital_page_reader import FetchedLink
from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.extraction_prompts import map_to_domain
from src.flows import ingest_indicadas_flow as flow
from src.indicadas import replies

scenarios("../../docs/features/fontes_indicadas.feature")

ACERVO = Path(__file__).resolve().parents[1] / "fixtures" / "duplicatas" / "acervo"
HOST = "https://www.exemplo.edu.br"
LISTING = f"{HOST}/editais/"
KEY_PATTERN = re.compile(r"CHAVE-(\d+)")
SCRAPER = '''NOME = "Instituto Exemplo"
FONTE_KEY = "instituto_exemplo"
ORGAO = "INSTITUTO EXEMPLO"
AMBITO = "institucional"
PAGINA = "https://www.exemplo.edu.br/editais/"

from bs4 import BeautifulSoup
from urllib.parse import urljoin


def extrair_links(html, url):
    soup = BeautifulSoup(html, "html.parser")
    return [{"url": urljoin(url, a["href"]), "texto": a.get_text(" ", strip=True)} for a in soup.find_all("a", href=True)]
'''


class FakeAI:
    """Responde pelo marcador da página; conta as chamadas."""

    def __init__(self):
        self.answers, self.calls = {}, []

    def _answer(self, text):
        match = KEY_PATTERN.search(text or "")
        return map_to_domain(self.answers[int(match.group(1))])

    def extract_from_pdf(self, pdf_bytes, filename, check_theme=False):
        from src.components.transforms.extraction_prompts import extract_text_with_pdfplumber

        return self.extract_from_text(extract_text_with_pdfplumber(pdf_bytes), filename)

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        self.calls.append(text)
        return self._answer(text)

    def classify_document_titles(self, titles):
        return {}

    def categorize_finep_by_description(self, description):
        return ""

    def read_eligibility(self, text, filename, finep=False):
        return {}


class FakeIssues:
    can_reply = True

    def __init__(self):
        self.comments, self.closed, self.labels = [], [], []

    def comment(self, number, text):
        self.comments.append((number, text))

    def close(self, number):
        self.closed.append(number)

    def add_labels(self, number, labels):
        self.labels.append((number, list(labels)))


class FakeCollector:
    can_write = True

    def __init__(self):
        self.created = []

    def create_issue(self, title, body, labels):
        self.created.append((title, body, labels))
        return len(self.created)


class FakePRs:
    def __init__(self):
        self.states = {}

    def state(self, number):
        return self.states.get(number, ("open", False))


class Env:
    def __init__(self, tmp_path, monkeypatch, caplog):
        self.tmp, self.monkeypatch, self.caplog = tmp_path, monkeypatch, caplog
        self.output, self.archive = tmp_path / "data" / "output", tmp_path / "data" / "arquivo"
        self.scrapers = tmp_path / "indicadas"
        self.scrapers.mkdir()
        (tmp_path / "registry").mkdir()
        self.registry = str(tmp_path / "registry" / "fontes_indicadas.json")
        self.index = str(tmp_path / "registry" / "processed_editais.json")
        self.rejected = str(tmp_path / "registry" / "rejected_editais.json")
        self.ai, self.urls, self.items = FakeAI(), {}, []
        self.down, self.fetched_by_day, self.alerts, self.prs = False, {}, FakeCollector(), FakePRs()
        self.issues, self.initial, self.day = FakeIssues(), set(), None
        self._rejection = SimpleNamespace(
            record=rejection_store.record,
            get_active_keys=rejection_store.get_active_keys,
            get_active_reasons=rejection_store.get_active_reasons,
        )
        for name in store.DEFAULTS:
            monkeypatch.delenv(name, raising=False)

    # ---- páginas -----------------------------------------------------------------------------------------

    def add_page(self, title):
        n = len(self.items) + 1
        url = f"{HOST}/editais/item-{n}/"
        html = (f"<html><head><title>{title}</title></head><body><main><h1>{title}</h1>"
                f"<p>CHAVE-{n} Apoio a projetos de pesquisa. Inscrições abertas.</p></main></body></html>")
        self.urls[url] = FetchedLink(html=html, title=title, final_url=url)
        self.items.append((title, url))
        return n

    def listing_html(self):
        links = "".join(f'<li><a href="{url}">{title}</a></li>' for title, url in self.items)
        return f"<html><body><main><ul>{links}</ul></main></body></html>"

    def fetch_html(self, url):
        self.fetched_by_day.setdefault(self.day, []).append(url)
        if self.down or url != LISTING:
            raise requests.ConnectionError("fora do ar")
        return self.listing_html()

    def fetch(self, url):
        found = self.urls.get(url)
        if found is None:
            raise requests.ConnectionError("fora do ar")
        return found

    # ---- execução ------------------------------------------------------------------------------------------

    def use_day(self, day):
        for name in ("record", "get_active_keys", "get_active_reasons"):
            self.monkeypatch.setattr(rejection_store, name, functools.partial(
                getattr(self._rejection, name), path=self.rejected, today=day))

    def run(self, day):
        self.day = day
        self.use_day(day)
        flow.run_pipeline(
            transform=EditalNormalizer(extraction_service=self.ai, today=day),
            sink=LocalJSONSink(str(self.output), archive_dir=str(self.archive)),
            registry_path=self.registry,
            processed_index_path=self.index,
            today=day,
            scrapers_dir=str(self.scrapers),
            source_options={
                "fetch_html": self.fetch_html, "fetch_document": self.fetch, "render_html": lambda url: "",
                "known_links": lambda: set(), "use_browser": False,
            },
            alerts_client=self.alerts,
            pr_client=self.prs,
        )

    def data(self):
        return store.load(self.registry)

    def new_files(self):
        return sorted(p for p in self.output.glob("*.json") if p.name not in self.initial)


@pytest.fixture
def env(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO")
    return Env(tmp_path, monkeypatch, caplog)


def answer(nome, orgao, prazo):
    return {
        "nome": nome, "descrição": "Apoio a projetos de pesquisa.", "orgão_fomento": orgao, "categoria": "pesquisa",
        "status": "aberto", "data_abertura": "", "data_encerramento": prazo,
        "cronograma": [{"evento": "Encerramento das inscrições", "data": prazo}], "tags": ["pesquisa"],
    }


# ---- Given ------------------------------------------------------------------------------------------------


@given("the portal collection has the real editais of the fixture")
def collection(env):
    shutil.copytree(ACERVO / "output", env.output)
    shutil.copytree(ACERVO / "arquivo", env.archive)
    env.initial = {p.name for p in env.output.glob("*.json")}


@given(parsers.parse('an approved scraper for the page "{page}"'))
def approved_scraper(env, page):
    (env.scrapers / "instituto_exemplo.py").write_text(SCRAPER, encoding="utf-8")


@given("there is no approved scraper")
def no_scraper(env):
    (env.scrapers / "instituto_exemplo.py").unlink()


@given(parsers.parse('the page lists "{title}"'))
def page_lists(env, title):
    env.add_page(title)


@given(parsers.parse('the AI reads it as "{nome}" from "{orgao}" until {prazo}'))
def ai_reads(env, nome, orgao, prazo):
    env.ai.answers[len(env.items)] = answer(nome, orgao, prazo)


@given("a broken scraper file in the scrapers folder")
def broken_scraper(env):
    (env.scrapers / "quebrado.py").write_text("def x(:\n", encoding="utf-8")


@given("the page has no edital links")
def page_empty(env):
    env.items.clear()


@given("the page is down")
def page_down(env):
    env.down = True


def _request_with_pr(env, pedido_id, issue, pr, key, tipo=store.TIPO_NOVA):
    data = env.data()
    pedido = store.add_pedido(data, pedido_id, tipo, store.ORIGEM_INDICACAO, LISTING, "INSTITUTO EXEMPLO", issue,
                              date(2026, 12, 10), fonte_key=key)
    pedido["estado"] = store.PR_ABERTO
    pedido["pr"] = pr
    store.save(data, env.registry)


@given(parsers.parse('the request "{pedido}" has an open pull request {pr:d} for the scraper "{key}"'))
def request_with_pr(env, pedido, pr, key):
    _request_with_pr(env, pedido, int(pedido[1:]), pr, key)


@given(parsers.parse("the pull request {pr:d} was closed without merge"))
def pr_closed(env, pr):
    env.prs.states[pr] = ("closed", False)


@given(parsers.parse('the correction request "{pedido}" has an open pull request {pr:d}'))
def correction_with_pr(env, pedido, pr):
    data = env.data()
    data["pedidos"][pedido]["estado"] = store.PR_ABERTO
    data["pedidos"][pedido]["pr"] = pr
    store.save(data, env.registry)


@given(parsers.parse("the indicated sources flow runs every day from {start} to {end}"))
@when(parsers.parse("the indicated sources flow runs every day from {start} to {end}"))
def run_range(env, start, end):
    day, last = date.fromisoformat(start), date.fromisoformat(end)
    while day <= last:
        env.run(day)
        day += timedelta(days=1)


# ---- When --------------------------------------------------------------------------------------------------


@when(parsers.parse("the indicated sources flow runs on {day}"))
def run_one(env, day):
    env.run(date.fromisoformat(day))


@when("the issue replies are sent")
def send_replies(env):
    data = env.data()
    replies.send_all(data, env.issues, env.day)
    store.save(data, env.registry)


@when("the scraper file is replaced by a corrected version")
def replace_scraper(env):
    (env.scrapers / "instituto_exemplo.py").write_text(SCRAPER + "\n# versão corrigida\n", encoding="utf-8")


# ---- Then --------------------------------------------------------------------------------------------------


@then("no new edital was published")
def nothing_new(env):
    assert env.new_files() == []


@then(parsers.parse("{count:d} new edital was published"))
@then(parsers.parse("{count:d} new editais were published"))
def new_count(env, count):
    assert len(env.new_files()) == count, [p.name for p in env.new_files()]


@then(parsers.parse('the published edital has the source key "{key}" and the community origin "{page}"'))
def source_key(env, key, page):
    edital = json.loads(env.new_files()[0].read_text(encoding="utf-8"))
    assert edital["fonte_key"] == key
    assert edital["fonte_comunidade"]["pagina_editais"] == page


@then(parsers.parse('the log says "{text}"'))
def log_says(env, text):
    assert text in env.caplog.text


@then(parsers.parse('the request "{pedido}" is "{estado}"'))
@then(parsers.parse('the correction request "{pedido}" is "{estado}"'))
def request_state(env, pedido, estado):
    assert env.data()["pedidos"][pedido]["estado"] == estado


@then(parsers.parse('the source "{key}" is active'))
def source_active(env, key):
    assert env.data()["fontes"][key]["estado"] == store.FONTE_ATIVA


@then(parsers.parse('the source "{key}" is active with {days:d} days without reading'))
def source_active_days(env, key, days):
    fonte = env.data()["fontes"][key]
    assert fonte["estado"] == store.FONTE_ATIVA and fonte["dias_sem_leitura"] == days


@then(parsers.parse('the source "{key}" is disabled'))
def source_disabled(env, key):
    fonte = env.data()["fontes"][key]
    assert fonte["estado"] == store.FONTE_DESATIVADA and "14 dias seguidos sem ler editais" in fonte["motivo_desativacao"]


@then(parsers.parse('the issue {issue:d} received "{text}"'))
def issue_received(env, issue, text):
    assert any(n == issue and text in body for n, body in env.issues.comments)


@then(parsers.parse('an alert issue about "{domain}" was opened'))
def alert_opened(env, domain):
    assert len(env.alerts.created) == 1 and domain in env.alerts.created[0][0]


@then("there is no correction request")
def no_correction(env):
    assert [p for p in env.data()["pedidos"].values() if p["tipo"] == store.TIPO_CORRECAO] == []


@then(parsers.parse("there is exactly {count:d} correction request"))
def correction_count(env, count):
    assert len([p for p in env.data()["pedidos"].values() if p["tipo"] == store.TIPO_CORRECAO]) == count


@then(parsers.parse("the page was not fetched on {day}"))
def not_fetched(env, day):
    assert env.fetched_by_day.get(date.fromisoformat(day), []) == []
