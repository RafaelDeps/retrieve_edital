"""
PDF sem texto lido como imagem pela IA (spec 013).

PDFs gerados no teste (escaneado = páginas sem camada de texto) e o cliente do
Gemini falso, que guarda as partes de cada chamada. Nada abre rede.
"""

import json
import re
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from google.genai import errors
from pytest_bdd import given, parsers, scenarios, then, when

from src.components.sources.capes_source import CapesSource
from src.components.sources.govbr_fetcher import FetchedDocument
from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.gemini_client import GeminiExtractionService
from src.domain.models import RawEdital
from src.flow_health import emit_flow_stats, parse_flow_stats
from src.flows.common import transform_all, visual_reads_of
from scripts import run_all_flows
from tests.pdf_builder import build_pdf, scanned_pdf, text_pdf

scenarios("../../docs/features/leitura_visual.feature")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "prazos"
CAPES_URL = "https://www.gov.br/capes/pt-br/assuntos/{name}"
ORIGINAL_KEY = "Edital_2818271"

SUCCESS = "URL_RETRIEVAL_STATUS_SUCCESS"
AURORA_ANSWER = {
    "nome": "Programa Aurora",
    "descricao": "Apoio em ciclos.",
    "cronograma": [
        {"evento": "Abertura das submissões", "data": "01/11/2026"},
        {"evento": "Encerramento das submissões", "data": "15/12/2026"},
    ],
}


class FakeModels:
    """Guarda as partes de cada chamada e responde a extração; links buscados com o status dado."""

    def __init__(self, url_status=SUCCESS):
        self.calls = []
        self.url_status = url_status

    def generate_content(self, model, contents, config=None):
        self.calls.append({"contents": contents, "config": config})
        if getattr(self, "error", None):
            raise self.error
        urls = []
        if isinstance(contents, list) and config is not None and config.tools:
            note = contents[0].split("Documentos para ler pelo link: ", 1)[1].splitlines()[0]
            urls = [u.strip() for u in note.split(";")]
        metadata = [SimpleNamespace(retrieved_url=u, url_retrieval_status=self.url_status) for u in urls]
        candidates = [SimpleNamespace(url_context_metadata=SimpleNamespace(url_metadata=metadata))]
        return SimpleNamespace(text=json.dumps(AURORA_ANSWER), candidates=candidates)


@pytest.fixture
def ctx():
    models = FakeModels()
    service = GeminiExtractionService(
        client=SimpleNamespace(models=models), clock=lambda: 0.0, sleep=lambda _s: None
    )
    return {"models": models, "service": service}


def _raw(pdf: bytes) -> RawEdital:
    return RawEdital(
        title="Programa Aurora", url="https://exemplo.org/aurora.pdf", raw_agency="CAPES",
        pdf_content=pdf, document_type="edital",
    )


class JinaFetcher:
    """O www.gov.br pelo Jina: a página real e os documentos como texto, com as páginas."""

    def __init__(self, html, texts):
        self.html = html
        self.texts = texts  # {trecho do link: (texto, páginas)}
        self.downloads = []

    def get_html(self, url, listing=False):
        return self.html

    def get_document(self, url):
        self.downloads.append(url)
        for key, (text, pages) in self.texts.items():
            if key in url:
                return FetchedDocument(text=text, pages=pages)
        return FetchedDocument(text="", pages=1)


# ---- Given ---------------------------------------------------------------


@given(parsers.parse(
    'a página real da CAPES "{name}" pelo Jina, com o original com texto e as alterações sem texto'
))
def given_aurora_amendments_scanned(ctx, name):
    ctx["name"] = name
    ctx["texts"] = {
        ORIGINAL_KEY: ("Programa Aurora: ciclos de inscrição. " + "x" * 3000, 12),
        "Edital_2829258": ("", 2),
        "edital_2853575": ("", 3),
    }


@given(parsers.parse('a página real da CAPES "{name}" pelo Jina, com todos os documentos sem texto'))
def given_aurora_all_scanned(ctx, name):
    ctx["name"] = name
    ctx["texts"] = {ORIGINAL_KEY: ("", 12), "Edital_2829258": ("", 2), "edital_2853575": ("", 3)}


@given(parsers.parse("um lote com {count:d} PDF escaneado de {pages:d} páginas"))
@given(parsers.parse("um lote com {count:d} PDFs escaneados de {pages:d} página"))
def given_batch(ctx, count, pages):
    ctx["batch"] = [_raw_numbered(n, scanned_pdf(pages)) for n in range(count)]


@given(parsers.parse("um lote com 1 PDF escaneado de {mb:d} MB"))
def given_big(ctx, mb):
    ctx["batch"] = [_raw_numbered(0, scanned_pdf(1, padding=mb * 1024 * 1024))]


@given(parsers.parse("o teto de {mb:d} MB por documento"))
def given_size_cap(monkeypatch, mb):
    from src.components.transforms import visual_reading

    monkeypatch.setenv(visual_reading.MAX_MB_ENV, str(mb))


@given("a cota diária da IA está esgotada")
def given_quota(ctx):
    ctx["models"].error = errors.ClientError(429, {"error": {
        "code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota",
        "details": [{"@type": "type.googleapis.com/google.rpc.QuotaFailure",
                     "violations": [{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}],
    }})


def _raw_numbered(n, pdf):
    raw = _raw(pdf)
    raw.title = f"Edital escaneado {n}"
    raw.url = f"https://exemplo.org/escaneado_{n}.pdf"
    return raw


@given("a página ainda traz o aviso de encerramento")
def given_notice(ctx):
    ctx["keep_notice"] = True


@given("a IA não consegue buscar os links")
def given_url_fails(ctx):
    ctx["models"].url_status = "URL_RETRIEVAL_STATUS_ERROR"


@given(parsers.parse("um edital com um PDF escaneado de {pages:d} páginas"))
def given_scanned(ctx, pages):
    ctx["pdf"] = scanned_pdf(pages)
    ctx["raw"] = _raw(ctx["pdf"])


@given("um edital com um PDF com texto suficiente")
def given_text_pdf(ctx):
    ctx["raw"] = _raw(text_pdf("Programa Aurora, apoio em ciclos " + "x" * 400))


@given("um edital com um PDF de 4 páginas e só a capa com texto")
def given_half_scanned(ctx):
    ctx["raw"] = _raw(build_pdf(["Programa Aurora - capa", None, None, None]))


# ---- When ----------------------------------------------------------------


@when(parsers.parse("o normalizador processa o edital em {today}"))
def when_normalize(ctx, today):
    normalizer = EditalNormalizer(extraction_service=ctx["service"], today=date.fromisoformat(today))
    ctx["normalizer"] = normalizer
    ctx["result"] = normalizer.process(ctx["raw"])


def _capes_raw(ctx):
    html = (FIXTURES / f"{ctx['name']}.html").read_text(encoding="utf-8")
    if not ctx.get("keep_notice"):
        html = re.sub(r"<p><strong>ATENÇÃO!</strong>.*?</p>", "", html, count=1, flags=re.S)
    ctx["fetcher"] = JinaFetcher(html, ctx["texts"])
    source = CapesSource(current_year=2026, fetcher=ctx["fetcher"])
    return source._extract_detail_page(CAPES_URL.format(name=ctx["name"]), "Fallback")


@when(parsers.parse("o item da CAPES é lido e transformado em {today}"))
def when_capes(ctx, today):
    ctx["raw"] = _capes_raw(ctx)
    normalizer = EditalNormalizer(extraction_service=ctx["service"], today=date.fromisoformat(today))
    ctx["normalizer"] = normalizer
    ctx["outcome"] = transform_all(normalizer, [ctx["raw"]])
    ctx["result"] = ctx["outcome"].valid[0] if ctx["outcome"].valid else None


@when(parsers.parse("o item da CAPES é lido e transformado em {today} junto com outro edital"))
def when_capes_batch(ctx, today):
    ctx["raw"] = _capes_raw(ctx)
    other = RawEdital(
        title="Outro edital", url="https://exemplo.org/outro.pdf", raw_agency="FAPES",
        pdf_text="Outro edital de apoio à pesquisa. " + "x" * 400, document_type="edital",
    )
    normalizer = EditalNormalizer(extraction_service=ctx["service"], today=date.fromisoformat(today))
    ctx["outcome"] = transform_all(normalizer, [ctx["raw"], other])


@when(parsers.parse("o lote é transformado em {today}"))
def when_batch(ctx, today):
    normalizer = EditalNormalizer(extraction_service=ctx["service"], today=date.fromisoformat(today))
    ctx["normalizer"] = normalizer
    ctx["outcome"] = transform_all(normalizer, ctx["batch"])


# ---- Then ----------------------------------------------------------------


@then(parsers.parse("{count:d} item vira DocumentReadError"))
def then_n_read_errors(ctx, count):
    assert [e.error_type for e in ctx["outcome"].errors] == ["DocumentReadError"] * count


@then(parsers.parse("a IA foi chamada {count:d} vezes"))
def then_calls(ctx, count):
    assert len(ctx["models"].calls) == count


@then(parsers.parse("{count:d} editais saem com prazo"))
def then_n_published(ctx, count):
    valid = ctx["outcome"].valid
    assert len(valid) == count
    assert all(e.data_encerramento == "2026-12-15" for e in valid)


@then(parsers.parse("o [flow-stats] mostra leitura_visual={count:d}"))
def then_flow_stats(ctx, capsys, count):
    capsys.readouterr()
    emit_flow_stats(
        raw_count=len(ctx["batch"]), new_count=len(ctx["outcome"].valid),
        visual_reads=visual_reads_of(ctx["normalizer"]),
    )
    line = capsys.readouterr().out
    assert f" leitura_visual={count}" in line
    ctx["stats"] = parse_flow_stats(line)
    assert ctx["stats"].visual_reads == count


@then(parsers.parse('o runner anota "{text}" sem Atenção'))
def then_runner(ctx, text):
    stats = parse_flow_stats(
        f"[flow-stats] raw=10 new=10 leitura_visual={ctx['stats'].visual_reads}"
    )
    result, observations = run_all_flows.build_observations(
        "CAPES", {"capes": 5}, {"capes": 15}, 100, [], 0, stats=stats
    )
    assert result == run_all_flows.RESULT_SUCCESS
    assert text in observations


@then("o item é adiado")
def then_deferred(ctx):
    assert ctx["normalizer"].deferred == [ctx["batch"][0].url]
    assert ctx["outcome"].errors == []


@then(parsers.parse("a IA recebeu numa chamada só os links {kind} {count:d} {what}"))
def then_links(ctx, kind, count, what):
    calls = ctx["models"].calls
    assert len(calls) == 1
    prompt = calls[0]["contents"][0]
    note = prompt.split("Documentos para ler pelo link: ", 1)[1].splitlines()[0]
    urls = [u.strip() for u in note.split(";")]
    assert len(urls) == count
    assert all(u.startswith("https://www.gov.br/capes/") for u in urls)
    assert calls[0]["config"].tools[0].url_context is not None
    assert ctx["raw"].read_failure == ""


@then(parsers.parse('o texto enviado marca "{first}" e "{second}"'))
def then_marks(ctx, first, second):
    text = ctx["raw"].pdf_text
    assert first in text and second in text
    assert text.index(first) < text.index(second)


@then(parsers.parse('o item é recusado como "{reason}"'))
def then_refused(ctx, reason):
    assert ctx["outcome"].valid == [] and ctx["outcome"].errors == []
    assert ctx["raw"].page_closing_notice.startswith("Em razão do esgotamento orçamentário")
    assert ctx["normalizer"].rejections[ctx["raw"].url] == reason


@then("nenhum documento foi baixado")
def then_no_download(ctx):
    assert ctx["fetcher"].downloads == []


@then("o item da CAPES vira DocumentReadError")
def then_read_error(ctx):
    errors = ctx["outcome"].errors
    assert [e.error_type for e in errors] == ["DocumentReadError"]
    assert errors[0].url == ctx["raw"].url


@then("o outro edital é publicado")
def then_other_published(ctx):
    assert [e.link for e in ctx["outcome"].valid] == ["https://exemplo.org/outro.pdf"]


@then(parsers.parse("o edital sai com encerramento em {closing}"))
def then_closing(ctx, closing):
    assert ctx["result"] is not None
    assert ctx["result"].data_encerramento == closing


@then("a IA recebeu o PDF inteiro numa chamada só")
def then_pdf_part(ctx):
    calls = ctx["models"].calls
    assert len(calls) == 1
    parts = calls[0]["contents"]
    assert isinstance(parts, list)
    assert parts[1].inline_data.mime_type == "application/pdf"
    assert parts[1].inline_data.data == ctx["raw"].pdf_content


@then("a IA recebeu só o texto")
def then_text_only(ctx):
    calls = ctx["models"].calls
    assert len(calls) == 1
    assert isinstance(calls[0]["contents"], str)


@then(parsers.parse("{count:d} documento foi lido como imagem"))
def then_visual_count(ctx, count):
    assert ctx["service"].visual_reads == count
