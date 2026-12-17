"""
Duplicatas e editais relacionados da comunidade (spec 017).

O acervo de teste (tests/fixtures/duplicatas/acervo) é copiado para tmp_path com
editais reais de CNPq, CAPES, CONIF, FINEP e FAPES. Uma fonte da comunidade lista
páginas de edital; a IA falsa responde pelo marcador "CHAVE-n" escrito em cada
página. Cadastro, índices e complementos ficam em tmp_path. Nada abre rede.
"""

import functools
import json
import re
import shutil
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
import requests
from pytest_bdd import given, parsers, scenarios, then, when

from src import community_complements_store as complements
from src import indicadas_store as store
from src import rejection_store
from src.components.sinks.json_sink import LocalJSONSink
from src.components.sources.edital_page_reader import FetchedLink
from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.extraction_prompts import map_to_domain
from tests.fakes.scraper_factory import write_scraper
from src.flows import ingest_indicadas_flow as flow

scenarios("../../docs/features/duplicatas_comunidade.feature")

ACERVO = Path(__file__).resolve().parents[1] / "fixtures" / "duplicatas" / "acervo"
HOST = "https://www.exemplo.edu.br"
LISTING = f"{HOST}/editais/"
KEY_PATTERN = re.compile(r"CHAVE-(\d+)")
# Nome curto do cenário -> arquivo real do acervo (o nome que o sink dá).
FIXTURE_FILES = {
    "cnpq_38": "chamada_cnpq_nº_382026_-_ciência_tecnologia_e_inovação_para_enfrentamento_ao_feminicídio_e_às_violências_de_gênero_contra_as_mulheres_no_brasil.json",
    "capes_22": "edital_nº_222026_-_programa_institucional_de_doutorado_sanduíche_no_exterior_pdse.json",
    "finep_startups": "programa_de_investimento_em_startups_inovadoras_2ª_rodada.json",
    "ufes_edital_3_2026": "edital_nº_32026_-_apoio_a_grupos_de_pesquisa.json",
}


class FakeAI:
    """Responde pelo marcador da página; conta as chamadas."""

    def __init__(self):
        self.answers = {}
        self.calls = []

    def _answer(self, text):
        match = KEY_PATTERN.search(text or "")
        answer = self.answers[int(match.group(1))]
        return map_to_domain(answer)

    def extract_from_pdf(self, pdf_bytes, filename, check_theme=False):
        from src.components.transforms.extraction_prompts import extract_text_with_pdfplumber

        # Spec 023: o PDF oficial do edital também é lido; a resposta segue o marcador "CHAVE-n".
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
        self.issues, self.comments, self.closed = [], [], []

    def list_open(self):
        return [issue for issue in self.issues if issue["number"] not in self.closed]

    def comment(self, number, text):
        self.comments.append((number, text))

    def close(self, number):
        self.closed.append(number)


class Env:
    def __init__(self, tmp_path, monkeypatch, caplog):
        self.tmp, self.monkeypatch, self.caplog = tmp_path, monkeypatch, caplog
        self.output = tmp_path / "data" / "output"
        self.archive = tmp_path / "data" / "arquivo"
        self.registry_dir = tmp_path / "registry"
        self.registry_dir.mkdir()
        self.store_path = str(self.registry_dir / "fontes_indicadas.json")
        self.scrapers = tmp_path / "indicadas"
        self.scrapers.mkdir()
        self.index = str(self.registry_dir / "processed_editais.json")
        self.rejected = str(self.registry_dir / "rejected_editais.json")
        self.complements_path = complements.path_next_to(self.index)
        self.ai = FakeAI()
        self.client = FakeIssues()
        self.urls = {}
        self.items = []  # (título do link, url)
        self.registry = {}
        self.ai_calls_per_run = []
        self.initial = set()
        self.files = dict(FIXTURE_FILES)
        self._rejection = SimpleNamespace(
            record=rejection_store.record,
            get_active_keys=rejection_store.get_active_keys,
            get_active_reasons=rejection_store.get_active_reasons,
        )
        for name in store.DEFAULTS:
            monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(complements.PENDING_TTL_ENV, raising=False)

    # ---- acervo e fonte ------------------------------------------------------------------

    def copy_acervo(self):
        shutil.copytree(ACERVO / "output", self.output)
        shutil.copytree(ACERVO / "arquivo", self.archive)
        self.initial = {p.name for p in self.output.glob("*.json")}

    def add_page(self, title, url=None):
        n = len(self.items) + 1
        url = url or f"{HOST}/editais/item-{n}/"
        html = (
            f"<html><head><title>{title}</title></head><body><main><h1>{title}</h1>"
            f"<p>CHAVE-{n} Apoio a projetos de pesquisa. Inscrições abertas.</p></main></body></html>"
        )
        self.urls[url] = FetchedLink(html=html, title=title, final_url=url)
        self.items.append((title, url))
        return n

    def listing_html(self):
        links = "".join(f'<li><a href="{url}">{title}</a></li>' for title, url in self.items)
        return f"<html><body><main><ul>{links}</ul></main></body></html>"

    def fetch_html(self, url):
        if url == LISTING:
            return self.listing_html()
        raise requests.ConnectionError("fora do ar")

    def fetch(self, url):
        found = self.urls.get(url)
        if found is None:
            raise requests.ConnectionError("fora do ar")
        return found

    def use_day(self, day):
        for name in ("record", "get_active_keys", "get_active_reasons"):
            self.monkeypatch.setattr(rejection_store, name, functools.partial(
                getattr(self._rejection, name), path=self.rejected, today=day))

    def sink(self):
        return LocalJSONSink(str(self.output), archive_dir=str(self.archive))

    def run(self, day):
        if not list(self.scrapers.glob("*.py")):
            write_scraper(self.scrapers, LISTING, "UNIVERSIDADE EXEMPLO")
        self.use_day(day)
        before = len(self.ai.calls)
        flow.run_pipeline(
            transform=EditalNormalizer(extraction_service=self.ai, today=day),
            sink=self.sink(),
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
        self.ai_calls_per_run.append(len(self.ai.calls) - before)

    # ---- leitura do resultado ------------------------------------------------------------

    def new_files(self):
        return sorted(p for p in self.output.glob("*.json") if p.name not in self.initial)

    def edital(self, name):
        path = self.output / self.files[name]
        if not path.exists():
            path = self.archive / self.files[name]
        return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def env(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO")
    return Env(tmp_path, monkeypatch, caplog)


def answer(nome, orgao, prazo=""):
    cronograma = [{"evento": "Encerramento das inscrições", "data": prazo}] if prazo else []
    data = {
        "nome": nome, "descrição": "Apoio a projetos de pesquisa.", "orgão_fomento": orgao,
        "categoria": "pesquisa", "status": "aberto", "data_abertura": "", "data_encerramento": prazo,
        "cronograma": cronograma, "tags": ["pesquisa"],
    }
    return data


# ---- Given ----------------------------------------------------------------------------------


@given("the portal collection has the real editais of the fixture")
def collection(env):
    env.copy_acervo()


@given(parsers.parse('a community source lists "{title}"'))
def lists(env, title):
    env.add_page(title)


@given(parsers.parse('that page also lists the document "{titulo}"'))
def page_document(env, titulo):
    _, url = env.items[-1]
    page = env.urls[url]
    link = f'<p><a href="{HOST}/files/regulamento.docx">{titulo}</a></p></main>'
    env.urls[url] = FetchedLink(html=page.html.replace("</main>", link), title=page.title, final_url=url)


@given("that page leads to its official edital PDF")
def official_pdf(env):
    from tests.pdf_builder import text_pdf

    n = len(env.items)
    title, url = env.items[-1]
    pdf_url = url.rstrip("/") + "/edital.pdf"
    page = env.urls[url]
    link = f'<p><a href="{pdf_url}">Edital completo (PDF)</a></p></main>'
    env.urls[url] = FetchedLink(html=page.html.replace("</main>", link), title=page.title, final_url=url)
    env.urls[pdf_url] = FetchedLink(content=text_pdf(f"CHAVE-{n} {title}. Apoio a projetos de pesquisa."), final_url=pdf_url)


@given(parsers.parse('the AI reads it as "{nome}" from "{orgao}" until {prazo}'))
def ai_reads(env, nome, orgao, prazo):
    env.ai.answers[len(env.items)] = answer(nome, orgao, prazo)


@given(parsers.parse('the AI reads it as "{nome}" from "{orgao}" without a deadline'))
def ai_reads_no_deadline(env, nome, orgao):
    env.ai.answers[len(env.items)] = answer(nome, orgao)


@given("the complements index is unreadable")
def unreadable_complements(env):
    Path(env.complements_path).write_text("{quebrado", encoding="utf-8")


# ---- When -----------------------------------------------------------------------------------


@when(parsers.parse("the community sources flow runs on {day}"))
def runs(env, day):
    env.run(date.fromisoformat(day))


# ---- Then -----------------------------------------------------------------------------------


@then("no new edital was published")
def nothing_new(env):
    assert env.new_files() == []


@then(parsers.parse("{count:d} new editais were published"))
@then(parsers.parse("{count:d} new edital was published"))
def new_count(env, count):
    assert len(env.new_files()) == count, [p.name for p in env.new_files()]


@then(parsers.parse('the log says "{text}"'))
def log_says(env, text):
    assert text in env.caplog.text


@then(parsers.parse('the edital "{name}" closes on {prazo}'))
def closes_on(env, name, prazo):
    assert env.edital(name)["data_encerramento"] == prazo


@then(parsers.parse('the edital "{name}" has the attachment "{titulo}"'))
def has_attachment(env, name, titulo):
    assert titulo in [a["titulo"] for a in env.edital(name)["anexos"]]


@then(parsers.parse('the edital "{name}" keeps its name'))
def keeps_name(env, name):
    original = json.loads((ACERVO / "output" / FIXTURE_FILES[name]).read_text(encoding="utf-8"))
    assert env.edital(name)["nome"] == original["nome"]


@then(parsers.parse("the AI was called {count:d} times on the last run"))
def ai_calls_last(env, count):
    assert env.ai_calls_per_run[-1] == count


# ---- Alterações (US2) -------------------------------------------------------------------------


@given(parsers.parse("pending amendments last {days:d} days"))
def pending_ttl(env, days):
    env.monkeypatch.setenv(complements.PENDING_TTL_ENV, str(days))


@when(parsers.parse('the UFES "{nome}" closing on {prazo} is published'))
def ufes_published(env, nome, prazo):
    data = json.loads((ACERVO / "output" / FIXTURE_FILES["ufes_edital_3_2026"]).read_text(encoding="utf-8"))
    number = re.search(r"(\d+)/(\d{4})", nome)
    data.update(
        nome=f"EDITAL Nº {number.group(1)}/{number.group(2)} - APOIO A PROJETOS",
        link=f"{HOST}/files/edital-{number.group(1)}-{number.group(2)}.pdf",
        data_encerramento=prazo,
        cronograma=[{"evento": "Inscrições", "data": prazo}],
    )
    path = env.output / f"ufes_edital_{number.group(1)}_{number.group(2)}.json"
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    env.initial.add(path.name)
    env.files[path.stem] = path.name


def _own_source_rewrite(env, name, with_amendment):
    """A fonte própria relê o edital e regrava o JSON pelo roteiro comum."""
    from src.domain.models import EditalDomain
    from src.flows.common import FlowSpec, run_standard_pipeline

    data = json.loads((ACERVO / "output" / FIXTURE_FILES[name]).read_text(encoding="utf-8"))
    if with_amendment:
        comunidade = [a for a in env.edital(name)["anexos"] if a["link"].startswith(HOST)]
        data["anexos"] = data["anexos"] + comunidade
    domain = EditalDomain(**data)
    raw = SimpleNamespace(title=domain.nome, url=domain.link)
    run_standard_pipeline(
        FlowSpec(data["fonte_key"], "fonte própria"),
        make_source=lambda seen: None,
        source=SimpleNamespace(read=lambda: [raw], last_listing_count=1),
        transform=SimpleNamespace(process=lambda item: domain, rejections={}, deferred=[]),
        sink=env.sink(),
        processed_index_path=env.index,
        today=date(2026, 12, 17),
    )


@when(parsers.parse('the CNPq flow rewrites "{name}" as it reads it'))
def own_rewrite(env, name):
    _own_source_rewrite(env, name, with_amendment=False)


@when(parsers.parse('the CNPq flow rewrites "{name}" with the amendment among its attachments'))
def own_rewrite_with_amendment(env, name):
    _own_source_rewrite(env, name, with_amendment=True)


@then(parsers.parse('the edital "{name}" has {count:d} attachment'))
def attachment_count(env, name, count):
    assert len(env.edital(name)["anexos"]) == count, env.edital(name)["anexos"]


# ---- Respostas da indicação (US3) -------------------------------------------------------------

ISSUE = 41


@given(parsers.parse('the portal has a suggestion of "{title}"'))
def suggestion(env, title):
    n = env.add_page(title)
    _, url = env.items[-1]
    body = (
        f"### Link oficial do edital\n\n{url}\n\n### Órgão de fomento / Instituição\n\nUFES\n\n"
        "### Prazo de encerramento (opcional)\n\n_No response_\n\n### Observações (opcional)\n\n_No response_"
    )
    env.client.issues.append({"number": ISSUE, "title": f"[Indicação] {title}", "body": body, "labels": [], "state": "OPEN"})
    return n


@when(parsers.parse("the community flow runs on {day}"))
def community_runs(env, day):
    from src.flows import ingest_comunidade_flow

    today = date.fromisoformat(day)
    env.use_day(today)
    before = len(env.ai.calls)
    ingest_comunidade_flow.run_pipeline(
        transform=EditalNormalizer(extraction_service=env.ai, today=today),
        sink=env.sink(),
        client=env.client,
        processed_index_path=env.index,
        registry_path=env.store_path,
        fetch_html=lambda url: (_ for _ in ()).throw(requests.ConnectionError("sem rede")),
        today=today,
        source_options={"fetch": env.fetch, "known_links": lambda: set()},
    )
    env.ai_calls_per_run.append(len(env.ai.calls) - before)


@then(parsers.parse('the suggestion is answered with "{text}"'))
def answered(env, text):
    assert any(text in comment for _, comment in env.client.comments), env.client.comments


@then("the suggestion is closed")
def closed(env):
    assert ISSUE in env.client.closed


@then("the suggestion is open")
def still_open(env):
    assert ISSUE not in env.client.closed


@then(parsers.parse("the suggestion was answered {count:d} time"))
def answered_times(env, count):
    assert len(env.client.comments) == count, env.client.comments
