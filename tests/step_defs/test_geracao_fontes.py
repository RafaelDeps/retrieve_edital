"""
Geração de scrapers por indicação (spec 022): da indicação ao PR, falhas, segurança, travas e correções.

Nada abre rede, IA nem GitHub: páginas reais salvas (tests/fixtures/indicadas/paginas), IA e API de PRs
falsas, o git não é usado (o ramo é simulado) e o registro, a pasta de trabalho e o "repositório" ficam em
tmp_path.
"""

import json
import os
import shutil
from datetime import date
from pathlib import Path

import pytest
import requests
from pytest_bdd import given, parsers, scenarios, then, when

from src import indicadas_store as store
from src.indicadas import generation_run, publish, pull_requests as prs
from tests.fakes.fake_scraper_ai import FakeScraperAI

scenarios("../../docs/features/geracao_fontes.feature")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "indicadas"
EXEMPLO = (FIXTURES / "exemplo" / "exemplo_instituto.py").read_text(encoding="utf-8")
TODAY = date(2026, 12, 17)
PAGINA = "https://www.ufmg.br/prpq/editais/"


def bloco(codigo):
    return f"```python\n{codigo}\n```"


class FakePRs:
    repo = "dono/repo"

    def __init__(self):
        self.open, self.week, self.created, self.fail_listing = 0, 0, [], False

    def open_count(self):
        if self.fail_listing:
            raise prs.PullRequestsError("listar os PRs: HTTP 403")
        return self.open

    def week_count(self, today):
        return self.week

    def create(self, head, base, title, body):
        self.created.append({"head": head, "base": base, "title": title, "body": body})
        return 100 + len(self.created)


class Env:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.registry = str(tmp_path / "registry" / "fontes_indicadas.json")
        self.repo = tmp_path / "repo"
        self.work = str(tmp_path / "work")
        (self.repo / "src/components/sources/indicadas").mkdir(parents=True)
        example = self.repo / "tests/fixtures/indicadas/exemplo"
        example.mkdir(parents=True)
        shutil.copy(FIXTURES / "exemplo" / "exemplo_instituto.py", example)
        self.pages = {PAGINA: (FIXTURES / "paginas" / "lista_paginada.html").read_text(encoding="utf-8")}
        self.down = set()
        self.ai = FakeScraperAI([bloco(EXEMPLO)])
        self.prs = FakePRs()
        self.environ = {}
        self.summary = None
        self.opened = []
        self.branches = []
        self.today = TODAY

    # ---- rede e documentos falsos ----------------------------------------------------------------

    def fetch_html(self, url):
        if url in self.down or url not in self.pages:
            raise requests.ConnectionError("fora do ar")
        return self.pages[url]

    @staticmethod
    def fetch_document(url):
        return b"%PDF-1.4 falso", None, ""

    # ---- registro ------------------------------------------------------------------------------------

    def data(self):
        return store.load(self.registry)

    def add_request(self, pagina=PAGINA, issue=10, **kw):
        data = self.data()
        store.add_pedido(data, store.pedido_id(issue=issue), store.TIPO_NOVA, store.ORIGEM_INDICACAO, pagina,
                         kw.pop("instituicao", "UFMG"), issue, kw.pop("criado_em", TODAY), **kw)
        store.save(data, self.registry)

    # ---- execução --------------------------------------------------------------------------------------

    def generate(self):
        self.summary = generation_run.run(
            self.registry, str(self.repo), self.work, self.today, self.ai, self.fetch_html, self.prs,
            self.fetch_document, render_html=None, environ=self.environ,
        )

    def open_prs(self):
        def prepare(repo_root, staging, key, nome, version=1, token="", base=""):
            branch = f"{prs.BRANCH_PREFIX}{key}" + (f"-v{version}" if version > 1 else "")
            self.branches.append((branch, prs.files_of(staging, key)))
            return branch

        publish.open_pull_requests(self.registry, str(self.repo), self.work, self.today, self.prs, "main",
                                   prepare=prepare)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


# ---- Given -------------------------------------------------------------------------------------------------


@given(parsers.parse('a pending indication of the page "{pagina}" from the issue {issue:d}'))
def _pending(env, pagina, issue):
    env.add_request(pagina, issue)


@given("the AI writes the reference scraper")
@when("the AI writes the reference scraper")
def _ai_reference(env):
    env.ai = FakeScraperAI([bloco(EXEMPLO)])


@given("the AI writes a scraper that finds no links")
def _ai_no_links(env):
    vazio = EXEMPLO.replace("return achados", "return []")
    env.ai = FakeScraperAI([bloco(vazio)])


@given("the AI cannot read editais")
def _ai_cannot_read(env):
    env.ai.extraction.unavailable = True


@given(parsers.parse('an approved scraper "{key}" that stopped reading'))
def _approved(env, key):
    (env.repo / "src/components/sources/indicadas" / f"{key}.py").write_text(EXEMPLO, encoding="utf-8")
    data = env.data()
    data["fontes"][key] = {"pagina": PAGINA, "estado": store.FONTE_DESATIVADA, "dias_sem_leitura": 14,
                           "codigo_hash": "x", "ultima_leitura_em": "2026-12-01"}
    store.save(data, env.registry)


@given(parsers.parse('a pending correction request for "{key}"'))
def _correction(env, key):
    data = env.data()
    store.add_pedido(data, store.pedido_id(fonte_key=key, n=1), store.TIPO_CORRECAO, store.ORIGEM_SAUDE, PAGINA,
                     "UFMG", None, TODAY, fonte_key=key, motivo="14 dias sem leitura")
    store.save(data, env.registry)


# ---- When --------------------------------------------------------------------------------------------------


@when("the generation step runs")
def _generate(env):
    env.generate()


@when("the pull request step runs")
def _publish(env):
    env.open_prs()


# ---- Then --------------------------------------------------------------------------------------------------


@then(parsers.parse('{count:d} pull request is opened for "{key}"'))
@then(parsers.parse('{count:d} pull requests are opened for "{key}"'))
def _opened(env, count, key):
    assert len(env.prs.created) == count
    assert all(key in pr["head"] for pr in env.prs.created)


@then(parsers.parse('{count:d} pull request is opened for "{key}" on the branch "{branch}"'))
def _opened_on(env, count, key, branch):
    assert [pr["head"] for pr in env.prs.created] == [branch] and count == 1


@then("no pull request is opened")
def _none_opened(env):
    assert env.prs.created == []


@then("the pull request has the scraper, the saved page, the expected links, the test, the scenario and the report")
def _files(env):
    _, files = env.branches[0]
    assert sorted(files) == sorted([
        "src/components/sources/indicadas/exemplo_instituto.py",
        "tests/fixtures/indicadas/exemplo_instituto/pagina.html",
        "tests/fixtures/indicadas/exemplo_instituto/links_esperados.json",
        "tests/indicadas/test_exemplo_instituto.py",
        "docs/features/indicadas/exemplo_instituto.feature",
        "docs/indicadas/exemplo_instituto.md",
    ])


@then(parsers.parse('the request "{pedido}" is "{estado}"'))
def _state(env, pedido, estado):
    assert env.data()["pedidos"][pedido]["estado"] == estado


@then(parsers.parse('the report lists {links:d} links and the deadline "{prazo}"'))
def _report(env, links, prazo):
    body = env.prs.created[0]["body"]
    assert f"Links de edital encontrados: {links}" in body and prazo in body
    assert "RafaelDeps/portal_edital#10" in body


@then("the report says the deadline was not read")
def _report_unread(env):
    assert "prazo não lido (IA indisponível)" in env.prs.created[0]["body"]


@then("the collection has no edital and no scraper is registered as a source")
def _nothing_in_collection(env):
    assert not (env.tmp / "data").exists()
    assert env.data()["fontes"] == {}
    assert list((env.repo / "src/components/sources/indicadas").glob("*.py")) == []


@then(parsers.parse('the prompt carried the old code of "{key}"'))
def _prompt_old_code(env, key):
    assert any(EXEMPLO.splitlines()[0] in prompt and "CORREÇÃO" in prompt for prompt in env.ai.prompts)


# ---- US2 e US3: mais passos ------------------------------------------------------------------------------

from datetime import timedelta  # noqa: E402

from src.components.transforms.extraction_service import AIUnavailableError  # noqa: E402
from src.indicadas import generator, replies, static_check  # noqa: E402

NO_LINKS = EXEMPLO.replace("return achados", "return []")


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


@given("the AI always writes a scraper that finds no links")
def _ai_always_no_links(env):
    env.ai = FakeScraperAI([bloco(NO_LINKS)])


@given("the AI always writes the reference scraper")
def _ai_always_reference(env):
    env.ai = FakeScraperAI([bloco(EXEMPLO)])


@given("the AI writes a scraper that finds no links three times and then the reference scraper")
def _ai_three_failures(env):
    env.ai = FakeScraperAI([bloco(NO_LINKS)] * 3 + [bloco(EXEMPLO)])


@given("the second page is the same list")
def _second_page(env):
    env.pages["https://www.ufmg.br/prpq/outra/"] = env.pages[PAGINA]


@given("the page is down")
def _page_down(env):
    env.down.add(PAGINA)


@given("the AI is out of quota")
def _ai_out_of_quota(env):
    env.ai = FakeScraperAI([AIUnavailableError("sem cota")])


@given("the AI fails with a provider error and then writes the reference scraper")
def _ai_provider_error(env):
    env.ai = FakeScraperAI([RuntimeError("503 Service Unavailable"), bloco(EXEMPLO)])


@given(parsers.parse('a pending indication of the page "{pagina}" from the issue {issue:d} with {n:d} attempts today'))
def _pending_with_attempts(env, pagina, issue, n):
    env.add_request(pagina, issue)
    data = env.data()
    for _ in range(n):
        store.record_attempt(data["pedidos"][f"i{issue}"], TODAY, "falha anterior")
    store.save(data, env.registry)


@given(parsers.parse('the AI always writes the hostile scraper "{nome}"'))
def _ai_hostile(env, nome):
    env.ai = FakeScraperAI([bloco((FIXTURES / "hostis" / f"{nome}.py").read_text(encoding="utf-8"))])


@given("the AI always writes a scraper that creates a marker file when loaded")
def _ai_marker(env):
    env.marker = env.tmp / "marcador.txt"
    code = EXEMPLO.replace("NOME =", f'open({str(env.marker)!r}, "w").write("executou")\nNOME =', 1)
    env.ai = FakeScraperAI([bloco(code)])


@given("the static check is bypassed")
def _bypass_static(monkeypatch):
    monkeypatch.setattr(generator.static_check, "check", lambda *a, **k: static_check.CheckResult(True))


@when("the issue replies are sent")
def _send_replies(env):
    env.issues = FakeIssues()
    data = env.data()
    replies.send_all(data, env.issues, env.today)
    store.save(data, env.registry)


@when("the next day comes")
def _next_day(env):
    env.today = env.today + timedelta(days=1)


@when(parsers.parse("the page is indicated again in the issue {issue:d}"))
def _indicated_again(env, issue):
    data = env.data()
    assert store.creation_block(data, PAGINA) is None  # pedido não suportado não trava a nova indicação
    store.add_pedido(data, store.pedido_id(issue=issue), store.TIPO_NOVA, store.ORIGEM_INDICACAO, PAGINA, "UFMG",
                     issue, env.today)
    store.save(data, env.registry)


@then(parsers.parse("the AI was called {count:d} times"))
def _ai_calls(env, count):
    assert env.ai.calls == count


@then(parsers.parse('the issue {issue:d} received "{text}"'))
def _issue_received(env, issue, text):
    assert any(number == issue and text in body for number, body in env.issues.comments)


@then(parsers.parse('the issue {issue:d} was closed with the label "{label}"'))
def _issue_closed(env, issue, label):
    assert issue in env.issues.closed and (issue, [label]) in env.issues.labels


@then(parsers.parse('the request "{pedido}" is "{estado}" with no attempts'))
def _state_no_attempts(env, pedido, estado):
    registered = env.data()["pedidos"][pedido]
    assert registered["estado"] == estado and registered["tentativas"] == []


@then(parsers.parse('the request "{pedido}" has {count:d} recorded attempts'))
def _recorded_attempts(env, pedido, count):
    assert len(env.data()["pedidos"][pedido]["tentativas"]) == count


@then(parsers.parse('the recorded failure mentions "{text}"'))
def _failure_mentions(env, text):
    assert any(text in attempt["falha"] for attempt in env.data()["pedidos"]["i10"]["tentativas"])


@then("the marker file does not exist")
def _no_marker(env):
    assert not env.marker.exists()


# ---- US4: travas e fila ---------------------------------------------------------------------------------------

from src.indicadas import enqueue  # noqa: E402


class FormIssues:
    def __init__(self):
        self.issues = []

    def list_open(self):
        return self.issues


def _form_body(pagina):
    return (f"### Página de editais da instituição\n\n{pagina}\n\n### Instituição\n\nInstituição de teste\n\n"
            "### Exemplo de edital dessa página (opcional)\n\n_No response_\n\n"
            "### Tipo de oferta (opcional)\n\n- [X] Pesquisa e bolsas\n\n### Observações (opcional)\n\n_No response_")


@given(parsers.parse('a source form issue {number:d} for the page "{pagina}"'))
def _form_issue(env, number, pagina):
    if not hasattr(env, "forms"):
        env.forms = FormIssues()
    env.forms.issues.append({"number": number, "title": "[Fonte] Teste", "body": _form_body(pagina),
                             "labels": [{"name": "indicacao-fonte"}]})


@when("the source forms are read")
def _read_forms(env):
    enqueue.from_source_forms(env.forms, env.today, env.registry, env.ai, env.fetch_html, environ=env.environ)


@given(parsers.parse("{count:d} generation pull requests are open"))
@when(parsers.parse("{count:d} generation pull requests are open"))
def _open_prs(env, count):
    env.prs.open = count


@given(parsers.parse("{count:d} generation pull requests were created this week"))
def _week_prs(env, count):
    env.prs.week = count


@given("the pull request listing is forbidden")
def _forbidden(env):
    env.prs.fail_listing = True


@given(parsers.parse('a pending indication of the page "{pagina}" from the issue {issue:d} created on "{dia}"'))
def _pending_created_on(env, pagina, issue, dia):
    env.add_request(pagina, issue, criado_em=date.fromisoformat(dia))


@given(parsers.parse("{count:d} pending indications of different pages"))
def _many_pending(env, count):
    for n in range(count):
        page = f"https://www.ufmg.br/prpq/pagina{n}/"
        env.pages[page] = env.pages[PAGINA]
        env.add_request(page, 30 + n)


@then(parsers.parse('the request "{pedido}" is "{estado}" waiting for "{motivo}"'))
def _waiting(env, pedido, estado, motivo):
    registered = env.data()["pedidos"][pedido]
    assert registered["estado"] == estado and registered["motivo"] == motivo


@then(parsers.parse('{generated:d} requests were generated and {waiting:d} is waiting for "{motivo}"'))
def _run_cap(env, generated, waiting, motivo):
    assert env.summary.generated == generated
    assert sum(1 for p in env.data()["pedidos"].values() if p["estado"] == store.PENDENTE and p["motivo"] == motivo) == waiting


@given("the AI writes a scraper with a different key for each indication")
def _ai_distinct_keys(env):
    env.ai = FakeScraperAI([bloco(EXEMPLO.replace("exemplo_instituto", f"site_{n}")) for n in range(3)])
