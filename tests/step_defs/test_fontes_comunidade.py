"""
Fontes da comunidade (spec 015): a página de editais de uma indicação publicada
vira fonte lida todo dia.

Nada abre rede: páginas de listagem são fixtures reais reduzidas
(tests/fixtures/fontes_comunidade/), os documentos dos editais e a IA são falsos,
e cadastro, índices e saída ficam em tmp_path.
"""

import functools
import json
from datetime import date
from pathlib import Path

import pytest
import requests
from pytest_bdd import given, parsers, scenarios, then, when

from scripts import run_all_flows
from src import community_sources_store as store
from src import rejection_store
from src.components.sinks.json_sink import LocalJSONSink
from src.components.sources.comunidade_source import ComunidadeSource
from src.components.sources.listing_links import candidate_links
from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.extraction_prompts import map_to_domain
from src.components.transforms.extraction_service import AIUnavailableError
from src.flow_health import parse_flow_stats
from src.flows import ingest_comunidade_flow as community_flow
from src.flows import ingest_fontes_comunidade_flow as flow
from src.processed_store import get_keys

scenarios("../../docs/features/fontes_comunidade.feature")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "fontes_comunidade"
CREATED = date(2026, 11, 1)


def fixture_html(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def day_of(text):
    return date.fromisoformat(text)


def listing_html(base_path, count, prefix="Edital"):
    items = "".join(
        f'<li><a href="{base_path}edital-{i}-2026.pdf">{prefix} {i}/2026 de apoio à pesquisa</a></li>'
        for i in range(1, count + 1)
    )
    return f"<html><body><main><ul>{items}</ul></main></body></html>"


class FakeAI:
    """Extração falsa: edital aberto (padrão), encerrado ou IA indisponível."""

    def __init__(self):
        self.deadline = "2027-01-20"
        self.unavailable = False
        self.calls = []
        self.confirm_default = True
        self.confirm_unavailable = False
        self.confirm_calls = []

    def _answer(self, filename):
        self.calls.append(filename)
        if self.unavailable:
            raise AIUnavailableError("cota diária esgotada")
        n = len(self.calls)
        return map_to_domain({
            "nome": f"Edital de apoio à pesquisa {n}/2026", "descrição": "Apoio a projetos de pesquisa.",
            "orgão_fomento": "", "categoria": "pesquisa", "status": "aberto",
            "data_abertura": "", "data_encerramento": self.deadline,
            "cronograma": [{"evento": "Encerramento das inscrições", "data": self.deadline}],
            "tags": ["pesquisa"],
        })

    def extract_from_pdf(self, pdf_bytes, filename, check_theme=False):
        return self._answer(filename)

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        return self._answer(filename)

    def classify_document_titles(self, titles):
        return {}

    def categorize_finep_by_description(self, description):
        return ""

    def read_eligibility(self, text, filename, finep=False):
        return {}

    def confirm_listing_page(self, url, title, link_texts):
        self.confirm_calls.append(url)
        if self.unavailable or self.confirm_unavailable:
            raise AIUnavailableError("cota diária esgotada")
        if self.confirm_default:
            return {"e_lista_de_editais": True, "motivo": "lista de editais"}
        return {"e_lista_de_editais": False, "motivo": "página de notícias"}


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


def suggestion(number, orgao, link, page=""):
    body = (
        f"### Link oficial do edital\n{link}\n\n### Órgão de fomento / Instituição\n{orgao}\n\n"
        "### Prazo de encerramento\n_No response_\n\n"
        f"### Página de editais da instituição (opcional)\n{page or '_No response_'}\n\n"
        "### Observações\n_No response_"
    )
    return {"number": number, "title": f"[Indicação] {orgao}", "body": body, "labels": [], "state": "OPEN"}


class Env:
    def __init__(self, tmp_path, monkeypatch, capsys):
        self.tmp, self.monkeypatch, self.capsys = tmp_path, monkeypatch, capsys
        self.store_path = str(tmp_path / "registry" / "fontes_comunidade.json")
        self.index = str(tmp_path / "registry" / "processed_editais.json")
        self.rejected = str(tmp_path / "registry" / "rejected_editais.json")
        self.output = tmp_path / "data" / "output"
        self.registry = {}
        self.saved = False
        self.pages, self.browser_pages, self.documents = {}, {}, {}
        self.down = set()
        self.browser_on = True
        self.max_pages = None
        self.ai = FakeAI()
        self.fetched, self.runs_fetched = [], []
        self.last_page = None
        self.last_link = None
        self.client = FakeIssues()
        self.flow_output = ""
        self.exit_code = None
        self._record = rejection_store.record
        self._active = rejection_store.get_active_keys
        self._reasons = rejection_store.get_active_reasons
        self.use_day(CREATED)

    # ---- rede falsa ---------------------------------------------------------------

    def use_day(self, day):
        self.monkeypatch.setattr(rejection_store, "record",
                                 functools.partial(self._record, path=self.rejected, today=day))
        self.monkeypatch.setattr(rejection_store, "get_active_keys",
                                 functools.partial(self._active, path=self.rejected, today=day))
        self.monkeypatch.setattr(rejection_store, "get_active_reasons",
                                 functools.partial(self._reasons, path=self.rejected, today=day))

    def fetch_html(self, url):
        self.fetched.append(url)
        if url in self.down or url not in self.pages:
            raise requests.ConnectionError("down")
        return self.pages[url]

    def render(self, url):
        if url not in self.browser_pages:
            raise RuntimeError("navegador sem página")
        return self.browser_pages[url]

    def fetch_document(self, url):
        if url in self.documents:
            return self.documents[url]
        return b"%PDF-1.4 falso", None, ""

    # ---- cadastro --------------------------------------------------------------------

    def add_source(self, page, institution):
        entry = store.add(self.registry, page, institution, 21, page + "edital-indicado.pdf",
                          store.DISCOVERY_FORM, CREATED)
        self.last_page = entry["pagina"]
        return entry

    def save_registry(self):
        if not self.saved:
            if self.registry:
                store.save(self.registry, self.store_path)
            self.saved = True

    def known(self):
        return {edital["link"] for edital in self.published()}

    def entry(self, page):
        return store.load(self.store_path)[store.find(store.load(self.store_path), page)]

    def links_of(self, page):
        return [link["url"] for link in candidate_links(self.pages[page], page)]

    # ---- execução -------------------------------------------------------------------------

    def run(self, day):
        self.save_registry()
        self.use_day(day)
        self.fetched = []
        self.capsys.readouterr()
        flow.run_pipeline(
            transform=EditalNormalizer(extraction_service=self.ai, today=day),
            sink=LocalJSONSink(str(self.output)),
            store_path=self.store_path,
            processed_index_path=self.index,
            today=day,
            source_options={
                "fetch_html": self.fetch_html,
                "fetch_document": self.fetch_document,
                "render_html": self.render,
                "known_links": self.known,
                "use_browser": self.browser_on,
                "max_pages": self.max_pages,
            },
        )
        self.flow_output = self.capsys.readouterr().out
        self.runs_fetched.append(list(self.fetched))

    def run_community(self, day):
        self.save_registry()
        self.use_day(day)
        reasons = rejection_store.get_active_reasons("comunidade")
        source = ComunidadeSource(client=self.client, fetch=self.fetch_document, known_links=self.known,
                                  resolved_links=set(reasons), resolved_reasons=reasons)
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

    def registered(self):
        return store.load(self.store_path)

    def published(self):
        if not self.output.is_dir():
            return []
        return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(self.output.glob("*.json"))]

    def rejected_entries(self):
        return rejection_store._load(self.rejected).get("fontes_comunidade") or {}

    def runner(self):
        counts = {"fontes_comunidade": 0}
        stats = parse_flow_stats(self.flow_output)
        return run_all_flows.build_observations("FONTES_COMUNIDADE", counts, counts, 0, [], 0, stats=stats)


@pytest.fixture
def env(tmp_path, monkeypatch, capsys):
    for name in store.DEFAULTS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.delenv(store.BROWSER_ENV, raising=False)
    return Env(tmp_path, monkeypatch, capsys)


# ---- Given: fontes --------------------------------------------------------------------


@given(parsers.parse('the active community source "{page}" of "{institution}" shows "{fixture}"'))
def source_shows(env, page, institution, fixture):
    env.add_source(page, institution)
    env.pages[page] = fixture_html(fixture)


@given(parsers.parse('the active community source "{page}" of "{institution}" is down'))
def source_down(env, page, institution):
    env.add_source(page, institution)
    env.down.add(page)


@given(parsers.parse('the active community source "{page}" of "{institution}" lists {count:d} new editais'))
def source_lists(env, page, institution, count):
    env.add_source(page, institution)
    env.pages[page] = listing_html(page, count)


@given(parsers.parse('the active community source "{page}" of "{institution}" lists one link to a public exam notice'))
def source_exam(env, page, institution):
    env.add_source(page, institution)
    link = page + "concurso-12-2026.pdf"
    env.pages[page] = (
        f'<html><body><ul><li><a href="{link}">Edital 12/2026 – Concurso público para professor</a></li>'
        "</ul></body></html>"
    )
    env.documents[link] = (
        None, "Edital de concurso público para professor efetivo do magistério superior.", "Concurso público"
    )


@given("all its links but the last are already processed and one of them was refused recently")
def known_and_refused(env):
    links = env.links_of(env.last_page)
    data = {"fontes_comunidade": links[:-2]}
    Path(env.index).parent.mkdir(parents=True, exist_ok=True)
    Path(env.index).write_text(json.dumps(data), encoding="utf-8")
    env.use_day(date(2026, 12, 8))
    rejection_store.record("fontes_comunidade", {links[-2]: "fora do tema: concurso público"})


@given("all its links but the last are already processed")
def known(env):
    links = env.links_of(env.last_page)
    Path(env.index).parent.mkdir(parents=True, exist_ok=True)
    Path(env.index).write_text(json.dumps({"fontes_comunidade": links[:-1]}), encoding="utf-8")


@given(parsers.parse('the AI reads every edital as closed on {day}'))
def closed(env, day):
    env.ai.deadline = day


@given("the AI quota is exhausted")
def quota(env):
    env.ai.unavailable = True


@given(parsers.parse('the source has the CSS hint "{selector}"'))
def hint(env, selector):
    env.registry[env.last_page]["dica"]["seletor_css"] = selector


@given(parsers.parse("the browser shows {count:d} edital links on that page"))
def browser_shows(env, count):
    env.browser_pages[env.last_page] = listing_html("/chamadas/", count, prefix="Chamada FAPEMIG")


@given("the browser is turned off")
def browser_off(env):
    env.browser_on = False


@given(parsers.parse('the page "{url}" shows "{fixture}"'))
def page_shows(env, url, fixture):
    env.pages[url] = fixture_html(fixture)


@given(parsers.parse("the limit of following pages is {count:d}"))
def page_limit(env, count):
    env.max_pages = count


@given(parsers.parse("the cap per source is {count:d}"))
def cap_source(env, count):
    env.monkeypatch.setenv(store.MAX_LINKS_PER_SOURCE_ENV, str(count))


@given(parsers.parse("the cap per run is {count:d}"))
def cap_run(env, count):
    env.monkeypatch.setenv(store.MAX_LINKS_PER_RUN_ENV, str(count))


@given(parsers.parse("the source has {days:d} failing days, the last one on {day}"))
def failing_days(env, days, day):
    env.registry[env.last_page].update(
        dias_falha_seguidos=days, ultima_falha_em=day, ultimo_erro="rede: ConnectionError"
    )


@given(parsers.parse("the source was disabled on {day} after 14 failing days and set back to active by hand"))
def reactivated(env, day):
    env.registry[env.last_page].update(
        estado="ativa", dias_falha_seguidos=14, ultima_falha_em=day, desativada_em=day,
        motivo_desativacao="14 dias seguidos com falha (sem links)",
    )


@given("the community source registry is unreadable")
def unreadable(env):
    Path(env.store_path).parent.mkdir(parents=True, exist_ok=True)
    Path(env.store_path).write_text("{quebrado", encoding="utf-8")
    env.saved = True


# ---- When -------------------------------------------------------------------------------


@when(parsers.parse("the community sources flow runs on {day}"))
@when(parsers.parse("the community sources flow runs again on {day}"))
def runs(env, day):
    env.run(day_of(day))


@when("the community sources flow runs as a script")
def runs_script(env):
    env.exit_code = flow.main(store_path=env.store_path)


# ---- Then -------------------------------------------------------------------------------


@then(parsers.parse("the AI was called {count:d} time"))
@then(parsers.parse("the AI was called {count:d} times"))
def ai_calls(env, count):
    assert len(env.ai.calls) == count


@then("the AI was not called")
def ai_not_called(env):
    assert env.ai.calls == []


@then(parsers.parse('1 edital is published from the community source "{page}"'))
def published_with_origin(env, page):
    published = env.published()
    assert len(published) == 1
    entry = env.entry(page)
    assert published[0]["fonte_key"] == "comunidade"
    assert "indicação da comunidade" in published[0]["tags"]
    assert published[0]["fonte_comunidade"] == {
        "dominio": entry["dominio"], "instituicao": entry["instituicao"], "pagina_editais": entry["pagina"],
    }
    assert published[0]["link"] == env.links_of(page)[-1]
    assert get_keys("fontes_comunidade", path=env.index)[-1] == published[0]["link"]


@then(parsers.parse("{count:d} editais are published"))
def published_count(env, count):
    assert len(env.published()) == count


@then("nothing is published")
def nothing(env):
    assert env.published() == []


@then(parsers.parse('the source "{page}" has {days:d} failing days and was read on {day}'))
def health_ok(env, page, days, day):
    entry = env.entry(page)
    assert entry["dias_falha_seguidos"] == days
    assert entry["ultima_leitura_em"] == day
    assert entry["ultimo_sucesso_em"] == day


@then(parsers.parse('the source "{page}" has {days:d} failing days'))
def health_days(env, page, days):
    assert env.entry(page)["dias_falha_seguidos"] == days


@then(parsers.parse('the source "{page}" is disabled with "{reason}"'))
def disabled(env, page, reason):
    entry = env.entry(page)
    assert entry["estado"] == "desativada"
    assert entry["motivo_desativacao"] == reason


@then(parsers.parse('the source "{page}" is active'))
def is_active(env, page):
    entry = env.entry(page)
    assert entry["estado"] == "ativa" and entry["desativada_em"] == ""


@then(parsers.parse('the link "{link}" is refused with "{reason}"'))
def refused(env, link, reason):
    assert env.rejected_entries()[link]["motivo"] == reason


@then(parsers.parse('the last link of the page is refused with "{reason}" until {day}'))
def refused_until(env, reason, day):
    saved = env.rejected_entries()[env.links_of(env.last_page)[-1]]
    assert saved["motivo"].startswith(reason)
    assert saved["valida_ate"] == day


@then(parsers.parse('only links with "{part}" were read'))
def only_read(env, part):
    published = env.published()
    assert published and all(part in edital["link"] for edital in published)


@then(parsers.parse("the flow reports {count:d} candidate links"))
def reports(env, count):
    assert parse_flow_stats(env.flow_output).raw_count == count


@then(parsers.parse('the page "{url}" was not fetched'))
def not_fetched(env, url):
    assert all(url not in run for run in env.runs_fetched)


@then(parsers.parse('the runner marks the flow as "{result}" with "{text}"'))
def runner_marks(env, result, text):
    got, observations = env.runner()
    assert got == result, observations
    assert text in observations, observations


@then(parsers.parse('{count:d} links of "{page}" are in neither index'))
def neither_index(env, count, page):
    processed = set(get_keys("fontes_comunidade", path=env.index))
    rejected = set(env.rejected_entries())
    outside = [link for link in env.links_of(page) if link not in processed and link not in rejected]
    assert len(outside) == count


@then(parsers.parse('the first page fetched on the last run was "{url}"'))
def first_fetched(env, url):
    assert env.runs_fetched[-1][0] == url


@then(parsers.parse("the script exits with code {code:d}"))
def exit_code(env, code):
    assert env.exit_code == code


@then("the registry file is unchanged")
def unchanged(env):
    assert Path(env.store_path).read_text(encoding="utf-8") == "{quebrado"


# ---- Promoção, dedução e travas (US1, US3, US4) ---------------------------------------


@given(parsers.parse(
    'the portal has the suggestion {number:d} of "{orgao}" for "{link}" with the listing page "{page}"'
))
def suggestion_with_page(env, number, orgao, link, page):
    env.client.issues.append(suggestion(number, orgao, link, page))
    env.last_link = link


@given(parsers.parse('the portal has the suggestion {number:d} of "{orgao}" for "{link}" without the listing page'))
def suggestion_without_page(env, number, orgao, link):
    env.client.issues.append(suggestion(number, orgao, link))
    env.last_link = link


@given("the AI says no page is an edital list")
def ai_says_no(env):
    env.ai.confirm_default = False


@given("the AI confirmation is out of quota")
def confirm_out_of_quota(env):
    env.ai.confirm_unavailable = True


@when("the AI quota comes back")
def quota_back(env):
    env.ai.confirm_unavailable = False


@given(parsers.parse("the cap of confirmations is {count:d}"))
def cap_confirmations(env, count):
    env.monkeypatch.setenv(store.MAX_CONFIRMATIONS_ENV, str(count))


@given(parsers.parse('the pages "{first}" and "{second}" list the indicated edital among 3 editais'))
def pages_list_edital(env, first, second):
    for page in (first, second):
        env.pages[page] = (
            "<html><head><title>Editais</title></head><body><ul>"
            f'<li><a href="{env.last_link}">Edital 3/2026 – Apoio à pesquisa</a></li>'
            f'<li><a href="{page}edital-4.pdf">Edital 4/2026 – Bolsas de iniciação</a></li>'
            f'<li><a href="{page}edital-5.pdf">Edital 5/2026 – Extensão tecnológica</a></li>'
            "</ul></body></html>"
        )


@given(parsers.parse('the page "{url}" is a news page that points to the indicated edital'))
def news_page(env, url):
    html = fixture_html("noticia.html")
    real = "https://www.gov.br/cnpq/pt-br/chamadas/todas-as-chamadas/chamadas-2026/chamada-no-23-2026/chamada-publica-cnpq-mir-no-23-2026"
    env.pages[url] = html.replace(real, env.last_link)


@given(parsers.parse("the weekly cap of new sources is {count:d} and one source was activated on {day}"))
def weekly_cap(env, count, day):
    env.monkeypatch.setenv(store.MAX_NEW_PER_WEEK_ENV, str(count))
    entry = env.add_source("https://www.outra.edu.br/editais/", "OUTRA INSTITUIÇÃO")
    entry["ativada_em"] = day


@when(parsers.parse("the community flow runs on {day}"))
@when(parsers.parse("the community flow runs again on {day}"))
def community_runs(env, day):
    env.run_community(day_of(day))


@then(parsers.parse('the source "{page}" is active, found by "{how}" from suggestion {number:d} on {day}'))
def promoted(env, page, how, number, day):
    entry = env.registered()[store.canonical_page(page)]
    assert entry["estado"] == "ativa"
    assert (entry["descoberta"], entry["issue"], entry["criada_em"], entry["ativada_em"]) == (how, number, day, day)
    assert entry["edital_origem"] == env.last_link
    assert entry["dominio"] == store.domain_of(page)
    assert entry["instituicao"]


@then(parsers.parse("the AI confirmed {count:d} page"))
@then(parsers.parse("the AI confirmed {count:d} pages"))
def confirmed(env, count):
    assert len(env.ai.confirm_calls) == count


@then(parsers.parse('suggestion {number:d} is answered with "{text}" and no monitoring line'))
def answered_without_monitoring(env, number, text):
    comments = [comment for n, comment in env.client.comments if n == number]
    assert any(text in comment for comment in comments), comments
    assert not any("📡" in comment for comment in comments), comments


@then(parsers.parse('suggestion {number:d} is answered with "{text}"'))
def answered(env, number, text):
    comments = [comment for n, comment in env.client.comments if n == number]
    assert any(text in comment for comment in comments), comments


@then("no community source is registered")
def none_registered(env):
    assert env.registered() == {}


@then(parsers.parse("the registry has {count:d} community source"))
def registry_size(env, count):
    assert len(env.registered()) == count


@then(parsers.parse('the source "{page}" is pending with "{reason}"'))
def pending(env, page, reason):
    entry = env.registered()[store.canonical_page(page)]
    assert (entry["estado"], entry["motivo_pendencia"], entry["ativada_em"]) == ("pendente", reason, "")
