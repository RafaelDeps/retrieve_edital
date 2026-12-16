"""
Operação das fontes da comunidade (spec 018): formulário "[Fonte]", aviso de
fonte desativada e resumo das fontes.

Nada abre rede: páginas reais da UFMG (tests/fixtures/fontes_comunidade/), IA de
confirmação falsa, clientes de issues falsos; cadastro, índices e resumo em
tmp_path.
"""

import functools
import json
from datetime import date, timedelta
from pathlib import Path

import pytest
import requests
from pytest_bdd import given, parsers, scenarios, then, when

from src import community_sources_store as store
from src import rejection_store
from src.components.sinks.json_sink import LocalJSONSink
from src.components.sources.comunidade_source import ComunidadeSource
from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.extraction_service import AIUnavailableError
from src.flows import ingest_comunidade_flow as community_flow

scenarios("../../docs/features/operacao_fontes.feature")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "fontes_comunidade"
PAGES = {
    "https://www.ufmg.br/prpq/": "home_instituicao.html",
    "https://www.ufmg.br/prpq/editais/": "lista_simples.html",
    "https://www.ufmg.br/prpq/editais/?o=aberto": "lista_simples.html",
    "https://www.ufmg.br/prpq/noticia/chamada-cnpq-mir-no-23-2026-programa-lelia-gonzalez-de-fomento-a-pesquisa/": "noticia.html",
}
FORM_ISSUE = 60


class FakeAI:
    def __init__(self):
        self.confirm_calls = []
        self.unavailable = False

    def confirm_listing_page(self, url, title, link_texts):
        self.confirm_calls.append(url)
        if self.unavailable:
            raise AIUnavailableError("cota diária esgotada")
        return {"e_lista_de_editais": True, "motivo": "lista de editais"}

    def extract_from_text(self, *args, **kwargs):
        raise AssertionError("nenhum edital é lido nestes cenários")

    extract_from_pdf = extract_from_text


class FakeIssues:
    def __init__(self):
        self.issues, self.comments, self.closed = [], [], []
        self.can_reply = True

    def list_open(self):
        return [issue for issue in self.issues if issue["number"] not in self.closed]

    def comment(self, number, text):
        self.comments.append((number, text))

    def close(self, number):
        self.closed.append(number)


def source_form(number, page, institution, example="_No response_"):
    body = (
        f"### Página de editais da instituição\n\n{page}\n\n### Instituição\n\n{institution}\n\n"
        f"### Exemplo de edital dessa página (opcional)\n\n{example}\n\n"
        "### Tipo de oferta (opcional)\n\n- [X] Pesquisa e bolsas\n- [ ] Inovação\n\n"
        "### Observações (opcional)\n\nTelefone do setor: (31) 0000-0000"
    )
    return {"number": number, "title": f"[Fonte] {institution}", "body": body,
            "labels": [{"name": "indicacao-fonte"}], "state": "OPEN"}


class Env:
    def __init__(self, tmp_path, monkeypatch, caplog):
        self.tmp, self.monkeypatch, self.caplog = tmp_path, monkeypatch, caplog
        self.registry_dir = tmp_path / "registry"
        self.registry_dir.mkdir()
        self.store_path = str(self.registry_dir / "fontes_comunidade.json")
        self.index = str(self.registry_dir / "processed_editais.json")
        self.rejected = str(self.registry_dir / "rejected_editais.json")
        self.output = tmp_path / "data" / "output"
        self.ai = FakeAI()
        self.client = FakeIssues()
        self._rejection = (rejection_store.record, rejection_store.get_active_keys, rejection_store.get_active_reasons)
        for name in store.DEFAULTS:
            monkeypatch.delenv(name, raising=False)

    def fetch_html(self, url):
        if url not in PAGES:
            raise requests.ConnectionError("fora do ar")
        return (FIXTURES / PAGES[url]).read_text(encoding="utf-8")

    def use_day(self, day):
        record, active, reasons = self._rejection
        self.monkeypatch.setattr(rejection_store, "record", functools.partial(record, path=self.rejected, today=day))
        self.monkeypatch.setattr(rejection_store, "get_active_keys", functools.partial(active, path=self.rejected, today=day))
        self.monkeypatch.setattr(rejection_store, "get_active_reasons", functools.partial(reasons, path=self.rejected, today=day))

    def registry(self):
        return store.load(self.store_path)

    def save(self, data):
        store.save(data, self.store_path)

    def run_indications(self, day):
        self.use_day(day)
        source = ComunidadeSource(client=self.client, fetch=lambda url: (_ for _ in ()).throw(requests.ConnectionError("x")),
                                  known_links=lambda: set())
        community_flow.run_pipeline(
            source=source,
            transform=EditalNormalizer(extraction_service=self.ai, today=day),
            sink=LocalJSONSink(str(self.output)),
            client=self.client,
            processed_index_path=self.index,
            store_path=self.store_path,
            fetch_html=self.fetch_html,
            today=day,
        )

    def form_comments(self, number=FORM_ISSUE):
        return [text for n, text in self.client.comments if n == number]


@pytest.fixture
def env(tmp_path, monkeypatch, caplog, capsys):
    # capsys pedido aqui para capturar o [flow-stats] desde o começo do cenário.
    caplog.set_level("INFO")
    return Env(tmp_path, monkeypatch, caplog)


# ---- Given ---------------------------------------------------------------------------------


@given(parsers.parse('the portal has a source form for "{page}" from "{institution}" with the example "{example}"'))
def form_with_example(env, page, institution, example):
    env.client.issues.append(source_form(FORM_ISSUE, page, institution, example))


@given(parsers.parse('the portal has a source form for "{page}" from "{institution}"'))
def form(env, page, institution):
    env.client.issues.append(source_form(FORM_ISSUE, page, institution))


@given(parsers.parse("the portal has {count:d} source forms with invalid links"))
def invalid_forms(env, count):
    for i in range(count):
        env.client.issues.append(source_form(100 + i, "não é um link", f"Instituição {i}"))


@given("the portal has an edital indication with an invalid link")
def edital_indication(env):
    body = (
        "### Link oficial do edital\n\nnão tenho o link\n\n### Órgão de fomento / Instituição\n\nUFMG\n\n"
        "### Prazo de encerramento (opcional)\n\n_No response_\n\n### Observações (opcional)\n\n_No response_"
    )
    env.client.issues.append({"number": 7, "title": "[Indicação] Edital", "body": body, "labels": [], "state": "OPEN"})


@given(parsers.parse('the source "{page}" is already registered'))
def registered(env, page):
    data = {}
    store.add(data, page, "UFMG", 21, page + "edital.pdf", store.DISCOVERY_FORM, date(2026, 11, 1))
    env.save(data)


@given(parsers.parse('the source "{page}" was disabled on {day}'))
def disabled(env, page, day):
    data = {}
    store.add(data, page, "UFMG", 21, page + "edital.pdf", store.DISCOVERY_FORM, date(2026, 11, 1))
    data[store.find(data, page)]["dias_falha_seguidos"] = 14
    store.disable(data, store.find(data, page), "14 dias seguidos com falha (rede: x)", date.fromisoformat(day))
    env.save(data)


@given(parsers.parse("{count:d} sources were activated this week"))
def weekly(env, count):
    data = {}
    for i in range(count):
        store.add(data, f"https://www.inst{i}.edu.br/editais/", f"Inst {i}", None, "", store.DISCOVERY_FORM, date(2026, 12, 14))
    env.save(data)


@given("the AI is unavailable")
def ai_unavailable(env):
    env.ai.unavailable = True


# ---- When ----------------------------------------------------------------------------------


@when(parsers.parse("the indications flow runs on {day}"))
def runs(env, day):
    env.run_indications(date.fromisoformat(day))


# ---- Then ----------------------------------------------------------------------------------


@then(parsers.parse('the source "{page}" is active from the source form'))
def active_from_form(env, page):
    data = env.registry()
    entry = data[store.find(data, page)]
    assert entry["estado"] == store.STATE_ACTIVE and entry["origem"] == store.ORIGIN_FORM_SOURCE
    assert entry["issue"] == FORM_ISSUE and entry["tipo_oferta"] == ["Pesquisa e bolsas"]


@then(parsers.parse('the source "{page}" is pending'))
def pending(env, page):
    data = env.registry()
    assert data[store.find(data, page)]["estado"] == store.STATE_PENDING


@then("no source is registered")
def none_registered(env):
    assert not any(e.get("origem") == store.ORIGIN_FORM_SOURCE for e in env.registry().values())


@then(parsers.parse('the form is answered with "{text}"'))
def answered(env, text):
    comments = env.form_comments()
    assert any(text in comment for comment in comments), comments
    assert all("0000-0000" not in comment for comment in comments)  # observações nunca aparecem


@then("the form was not answered")
def not_answered(env):
    assert env.form_comments() == []


@then("the form is closed")
def closed(env):
    assert FORM_ISSUE in env.client.closed


@then("the form is open")
def still_open(env):
    assert FORM_ISSUE not in env.client.closed


@then(parsers.parse("the AI confirmed {count:d} page"))
@then(parsers.parse("the AI confirmed {count:d} pages"))
def confirmed(env, count):
    assert len(env.ai.confirm_calls) == count, env.ai.confirm_calls


@then(parsers.parse("the AI confirmed at most {count:d} pages"))
def confirmed_at_most(env, count):
    assert 1 <= len(env.ai.confirm_calls) <= count, env.ai.confirm_calls


@then(parsers.parse("{count:d} forms were answered"))
def forms_answered(env, count):
    assert len({n for n, _ in env.client.comments}) == count


@then(parsers.parse('the edital indication is answered with "{text}"'))
def edital_answered(env, text):
    assert any(text in comment for n, comment in env.client.comments if n == 7), env.client.comments


# ---- Leitura diária: aviso (US2) e resumo (US3) ----------------------------------------------


class AlertsClient:
    def __init__(self):
        self.can_write = True
        self.created = []

    def create_issue(self, title, body, labels):
        if not self.can_write:
            raise requests.HTTPError("abrir issue de aviso: HTTP 403")
        self.created.append(title)
        return len(self.created)


def _ensure_daily(env):
    if not hasattr(env, "alerts"):
        env.alerts = AlertsClient()
        env.down = set()
        env.summary_env = {}
        env.flow_stats = ""


def _registry_with(env, page, institution, failing_days, last_failure):
    _ensure_daily(env)
    data = env.registry()
    entry = store.add(data, page, institution, 21, "", store.DISCOVERY_FORM, date(2026, 11, 1))
    if failing_days:
        entry.update(dias_falha_seguidos=failing_days, ultima_falha_em=last_failure, ultimo_erro="rede: ConnectionError",
                     ultima_leitura_em=last_failure)
    env.save(data)
    return entry


@given(parsers.parse('the active source "{page}" failed for {days:d} days until {day}'))
def failing_source(env, page, days, day):
    institution = "FAPEMIG" if "fapemig" in page else "UFMG"
    _registry_with(env, page, institution, days, day)
    if "fapemig" in page:
        env.down.add(page)


@given(parsers.parse('the disabled source "{page}"'))
def disabled_source(env, page):
    entry = _registry_with(env, page, "Instituto", 14, "2026-12-01")
    data = env.registry()
    store.disable(data, store.find(data, page), "14 dias seguidos com falha (rede: x)", date(2026, 12, 1))
    data[store.find(data, page)]["aviso_desativacao_em"] = "2026-12-01"
    env.save(data)


@given("its page is down")
def page_down(env):
    _ensure_daily(env)
    env.down.add("https://www.ufmg.br/prpq/editais/")


@given("the collector issues are not writable")
def not_writable(env):
    _ensure_daily(env)
    env.alerts.can_write = False


@given("the run summary goes to a file")
def summary_file(env):
    _ensure_daily(env)
    env.summary_env = {"GITHUB_STEP_SUMMARY": str(env.tmp / "summary.md")}


@when("the collector issues are writable again")
def writable(env):
    env.alerts.can_write = True


@when("its page is back")
def page_back(env):
    env.down.discard("https://www.ufmg.br/prpq/editais/")


@when(parsers.parse('the portal has a source form for "{page}" from "{institution}"'))
def form_later(env, page, institution):
    env.client.issues.append(source_form(FORM_ISSUE, page, institution))


@when(parsers.parse("the daily reading runs on {day}"))
def daily_runs(env, day):
    from src.flows import ingest_fontes_comunidade_flow as daily_flow

    _ensure_daily(env)
    today = date.fromisoformat(day)
    env.use_day(today)

    def fetch_html(url):
        if url in env.down or not url.startswith("https://www.ufmg.br/"):
            raise requests.ConnectionError("fora do ar")
        return (FIXTURES / "lista_simples.html").read_text(encoding="utf-8")

    daily_flow.run_pipeline(
        transform=EditalNormalizer(extraction_service=env.ai, today=today),
        sink=LocalJSONSink(str(env.output)),
        store_path=env.store_path,
        processed_index_path=env.index,
        today=today,
        source_options={
            "fetch_html": fetch_html,
            "fetch_document": lambda url: (_ for _ in ()).throw(requests.ConnectionError("x")),
            "render_html": lambda url: "",
            "known_links": lambda: set(),
            "use_browser": False,
        },
        alerts_client=env.alerts,
        environ=env.summary_env,
    )


@then(parsers.parse('the source "{page}" is disabled'))
def is_disabled(env, page):
    data = env.registry()
    assert data[store.find(data, page)]["estado"] == store.STATE_DISABLED


@then(parsers.parse('the source "{page}" is active'))
def is_active(env, page):
    data = env.registry()
    assert data[store.find(data, page)]["estado"] == store.STATE_ACTIVE


@then(parsers.parse('{count:d} alert was opened for "{domain}"'))
def alerts_opened(env, count, domain):
    assert env.alerts.created == [f"Fonte da comunidade desativada: {domain}"] * count


@then("no alert was opened")
def no_alert(env):
    assert env.alerts.created == []


@then(parsers.parse('the source "{page}" has no alert date'))
def no_alert_date(env, page):
    data = env.registry()
    assert data[store.find(data, page)]["aviso_desativacao_em"] == ""


@then(parsers.parse('the flow stats say "{text}"'))
def flow_stats(env, text, capsys):
    out = capsys.readouterr().out
    line = [row for row in out.splitlines() if row.startswith("[flow-stats]")][-1]
    assert text in line, line


@then(parsers.parse("the run summary has {count:d} sources"))
def summary_count(env, count):
    text = (env.tmp / "summary.md").read_text(encoding="utf-8")
    rows = [line for line in text.splitlines() if line.startswith("| http") or (line.startswith("| ") and "://" in line)]
    assert len(rows) == count, text


@then(parsers.parse('the run summary shows "{page}" with {days:d} failing days'))
def summary_row(env, page, days):
    text = (env.tmp / "summary.md").read_text(encoding="utf-8")
    row = next(line for line in text.splitlines() if f"| {page} |" in line)
    assert row.split("|")[5].strip() == str(days), row


@then(parsers.parse('the run summary says "{text}"'))
def summary_says(env, text):
    assert text in (env.tmp / "summary.md").read_text(encoding="utf-8")


@then(parsers.parse('the log says "{text}"'))
def log_says(env, text):
    assert text in env.caplog.text
