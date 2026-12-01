"""Montagem do pedido de leitura visual no Gemini (spec 013), com o cliente falso."""

import json
from types import SimpleNamespace

import pytest

from src.components.transforms import visual_reading as vr
from src.components.transforms.gemini_client import GeminiExtractionService
from src.components.transforms.visual_reading import VisualDocument
from tests.pdf_builder import scanned_pdf, text_pdf

SUCCESS = "URL_RETRIEVAL_STATUS_SUCCESS"
ANSWER = json.dumps({
    "nome": "Programa Aurora",
    "descricao": "Ciclos de apoio.",
    "cronograma": [{"evento": "Submissão ciclo 2", "data": "15/12/2026"}],
})


class FakeModels:
    def __init__(self, statuses=None):
        self.calls = []
        self.statuses = statuses

    def generate_content(self, model, contents, config=None):
        self.calls.append({"contents": contents, "config": config})
        candidates = []
        if self.statuses is not None:
            metadata = [SimpleNamespace(retrieved_url=url, url_retrieval_status=status)
                        for url, status in self.statuses]
            candidates = [SimpleNamespace(url_context_metadata=SimpleNamespace(url_metadata=metadata))]
        return SimpleNamespace(text=ANSWER, candidates=candidates)


def make_service(statuses=None):
    client = SimpleNamespace(models=FakeModels(statuses))
    service = GeminiExtractionService(client=client, clock=lambda: 0.0, sleep=lambda _s: None)
    return service, client.models


def link_doc(url="https://www.gov.br/capes/alteracao.pdf"):
    return VisualDocument("Alteração 1", url, None, None, vr.REASON_NO_TEXT)


def test_scanned_pdf_goes_whole_as_a_part():
    service, models = make_service()
    pdf = scanned_pdf(3)
    edital = service.extract_from_pdf(pdf, "aurora.pdf")
    assert edital is not None and edital.cronograma
    contents = models.calls[0]["contents"]
    assert isinstance(contents, list)
    assert contents[1].inline_data.data == pdf
    assert contents[1].inline_data.mime_type == "application/pdf"
    assert "publicados como imagem" in contents[0]
    config = models.calls[0]["config"]
    assert config.response_mime_type == "application/json"
    assert not config.tools
    assert service.visual_reads == 1


def test_pdf_with_enough_text_goes_as_text_only():
    service, models = make_service()
    service.extract_from_pdf(text_pdf("Edital de apoio " + "x" * 400), "edital.pdf")
    assert isinstance(models.calls[0]["contents"], str)
    assert service.visual_reads == 0


def test_half_scanned_pdf_is_read_as_image():
    service, models = make_service()
    pdf = text_pdf("Capa do edital", pages=4)  # ~14 caracteres por página
    service.extract_from_pdf(pdf, "meio.pdf")
    assert isinstance(models.calls[0]["contents"], list)
    assert service.visual_reads == 1


def test_document_without_file_goes_as_link_with_the_url_tool():
    url = "https://www.gov.br/capes/alteracao.pdf"
    service, models = make_service(statuses=[(url, SUCCESS)])
    edital = service.extract_from_text("=== EDITAL ORIGINAL: Aurora ===\nTexto", "aurora.pdf",
                                       visual_documents=[link_doc(url)])
    assert edital is not None
    call = models.calls[0]
    assert call["contents"][0].count(url) == 1
    assert "Documentos para ler pelo link" in call["contents"][0]
    assert call["config"].tools[0].url_context is not None
    assert call["config"].response_mime_type == "application/json"


def test_failed_url_retrieval_returns_none():
    url = "https://www.gov.br/capes/alteracao.pdf"
    service, _ = make_service(statuses=[(url, "URL_RETRIEVAL_STATUS_ERROR")])
    assert service.extract_from_text("", "aurora.pdf", visual_documents=[link_doc(url)]) is None


def test_missing_retrieval_report_returns_none():
    service, _ = make_service(statuses=None)
    assert service.extract_from_text("", "aurora.pdf", visual_documents=[link_doc()]) is None


def test_documents_over_the_limits_are_not_sent(caplog):
    service, models = make_service()
    big = VisualDocument("Grande", "", b"%PDF" + b"x" * (21 * 1024 * 1024), 2, vr.REASON_NO_TEXT)
    long = VisualDocument("Longo", "", b"%PDF", 61, vr.REASON_NO_TEXT)
    assert service.extract_from_text("", "x.pdf", visual_documents=[big, long]) is None
    assert models.calls == []
    assert service.visual_reads == 0


def test_cap_per_run(monkeypatch):
    monkeypatch.setenv(vr.MAX_PER_RUN_ENV, "2")
    service, models = make_service()
    for n in range(3):
        service.extract_from_pdf(scanned_pdf(1), f"doc{n}.pdf")
    assert service.visual_reads == 2
    assert len(models.calls) == 2  # o 3º, sem texto e sem leitura visual, não chama a IA


@pytest.mark.parametrize("docs", [None, []])
def test_without_visual_documents_empty_text_does_not_call(docs):
    service, models = make_service()
    assert service.extract_from_text("  ", "x.pdf", visual_documents=docs) is None
    assert models.calls == []
