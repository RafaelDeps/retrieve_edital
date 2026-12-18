"""Leitura de link de edital da comunidade (spec 016): fetch com HTML, documentos da página e leitura pelo PDF."""

from pathlib import Path
from types import SimpleNamespace

import pytest
import requests

from src.components.sources import edital_page_reader as reader
from src.components.sources.edital_page_reader import (
    FetchedLink,
    as_fetched_link,
    fetch_link,
    page_documents,
    read_from_page,
)
from tests.pdf_builder import scanned_pdf, text_pdf

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "leitura_completa"
FAPESC = "https://fapesc.sc.gov.br/edital-suplementar-fapesc-n-o-66-2025-programa-horizonte-europa-2026-2027/"
FAPESC_PDF = "https://fapesc.sc.gov.br/wp-content/uploads/2025/11/documento_do_processo_materializado-3.pdf"
FAPESP = "https://fapesp.br/comunicarciencia"
EXEMPLO = "https://www.exemplo.edu.br/editais/edital-3-2026/"


def html(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def page(name, url):
    return FetchedLink(html=html(name), text="", title="Edital", final_url=url)


# ---- fetch_link (T006) --------------------------------------------------------------------


def _response(body, content_type):
    return SimpleNamespace(content=body, headers={"content-type": content_type}, raise_for_status=lambda: None)


def test_fetch_link_pdf_and_page(monkeypatch):
    pages = {
        "https://x.edu.br/edital.pdf": _response(b"%PDF-1.4", "application/pdf"),
        "https://x.edu.br/edital": _response(b"<html><title>Edital 3</title><p>texto</p></html>", "text/html"),
    }
    monkeypatch.setattr(reader.requests, "get", lambda url, timeout, headers: pages[url])
    pdf = fetch_link("https://x.edu.br/edital.pdf")
    assert (pdf.content, pdf.html, pdf.is_page) == (b"%PDF-1.4", None, False)
    found = fetch_link("https://x.edu.br/edital")
    assert found.is_page and found.title == "Edital 3" and "texto" in found.text
    assert found.final_url == "https://x.edu.br/edital"


def test_fetch_link_recognizes_a_pdf_served_as_octet_stream(monkeypatch):
    # Caso real (spec 021): o Google Drive serve o PDF do Granioter Acelera 2026 assim.
    url = "https://drive.google.com/uc?export=download&id=1W11h5dleqyV211i8hiT1nHS6KHKg2SX-"
    monkeypatch.setattr(reader.requests, "get",
                        lambda u, timeout, headers: _response(b"%PDF-1.5 granioter", "application/octet-stream"))
    found = fetch_link(url)
    assert (found.content, found.is_page) == (b"%PDF-1.5 granioter", False)


def test_fetch_link_follows_meta_refresh(monkeypatch):
    redirect = b"<meta http-equiv=\"refresh\" content=\"0; URL='https://fapesp.br/comunicarciencia'\">"
    pages = {
        "https://fapesp.br/18498": _response(redirect, "text/html"),
        FAPESP: _response(html("fapesp_comunicar_ciencia.html").encode(), "text/html"),
    }
    monkeypatch.setattr(reader.requests, "get", lambda url, timeout, headers: pages[url])
    found = fetch_link("https://fapesp.br/18498")
    assert found.final_url == FAPESP and found.title == "Edital Comunicar Ciência – 2026"


def test_fetch_link_govbr_jina_text_has_no_html():
    govbr = SimpleNamespace(get_document=lambda url: SimpleNamespace(text="Edital em texto", content=None))
    found = fetch_link("https://www.gov.br/x/edital", govbr)
    assert found.html is None and found.text == "Edital em texto"


def test_legacy_tuple_is_accepted():
    found = as_fetched_link((None, "texto da página", "Título"), "https://x.edu.br/a")
    assert (found.is_page, found.text, found.title, found.final_url) == (False, "texto da página", "Título", "https://x.edu.br/a")


# ---- page_documents (T007) -------------------------------------------------------------------


def test_fapesc_page_documents():
    documents = page_documents(html("fapesc_66_2025.html"), FAPESC)
    assert [d["titulo"] for d in documents] == [
        "ACESSE O EDITAL COMPLETO",
        "PASSO A PASSO SUBMISSÃO DE PROPOSTAS NO SIGFAPESC",
        "FORMULÁRIO PARA ELEGIBILIDADE",
        "RESULTADO PRELIMINAR DA ADMISSIBILIDADE",
        "RESULTADO FINAL DE ADMISSIBILIDADE",
        "RESULTADO DE MÉRITO PARCIAL",
        "RESULTADO FINAL DE MÉRITO",
    ]
    assert documents[0]["link"] == FAPESC_PDF  # fragmento removido
    assert documents[2]["tipo"] == "docx" and documents[0]["tipo"] == "pdf"


def test_fapesp_site_pdfs_are_not_page_documents():
    assert page_documents(html("fapesp_comunicar_ciencia.html"), FAPESP) == []


def test_relative_links_use_the_final_url_and_menu_is_ignored():
    documents = page_documents(html("pagina_com_retificacao.html"), EXEMPLO)
    assert [d["link"] for d in documents] == [
        "https://www.exemplo.edu.br/files/edital-3-2026.pdf",
        "https://www.exemplo.edu.br/files/retificacao-1-edital-3-2026.pdf",
        "https://www.exemplo.edu.br/files/anexo-i-formulario.docx",
    ]  # "Regimento interno" está no menu


def test_repeated_document_and_untitled_link():
    page_html = '<a href="/a/edital.pdf">Edital</a><a href="/a/edital.pdf#p2">Edital</a><a href="/a/b.pdf"></a>'
    documents = page_documents(page_html, "https://x.edu.br/")
    assert [(d["titulo"], d["link"]) for d in documents] == [
        ("Edital", "https://x.edu.br/a/edital.pdf"), ("b.pdf", "https://x.edu.br/a/b.pdf"),
    ]


# ---- read_from_page (US1) -------------------------------------------------------------------


class Documents:
    def __init__(self, files):
        self.files, self.calls = files, []

    def __call__(self, url):
        self.calls.append(url)
        value = self.files.get(url)
        if value is None:
            raise requests.ConnectionError("fora do ar")
        return FetchedLink(content=value, final_url=url)


EDITAL_TEXT = "EDITAL N 3/2026 Apoio a Grupos de Pesquisa. Inscricoes ate 10/03/2027. " * 20  # o gerador de PDF de teste nao codifica acentos


def test_fapesc_reads_the_edital_pdf_only():
    documents = Documents({FAPESC_PDF: text_pdf(EDITAL_TEXT)})
    reading = read_from_page(page("fapesc_66_2025.html", FAPESC), documents)
    assert reading.origin == "documento" and reading.reason == reader.REASON_FROM_PDF
    assert documents.calls == [FAPESC_PDF]  # nenhum resultado, manual ou formulário baixado
    assert "Inscricoes ate 10/03/2027" in reading.text
    assert "Fluxo contínuo até 30/06/2028" in reading.text  # a página vai junto
    assert len(reading.anexos) == 7


def test_edital_with_amendment():
    base = "https://www.exemplo.edu.br/files/"
    documents = Documents({
        base + "edital-3-2026.pdf": text_pdf(EDITAL_TEXT),
        base + "retificacao-1-edital-3-2026.pdf": text_pdf("RETIFICACAO N 1. Prazo prorrogado para 20/03/2027. " * 10),
    })
    reading = read_from_page(page("pagina_com_retificacao.html", EXEMPLO), documents)
    assert reading.origin == "documento"
    assert "20/03/2027" in reading.text and "10/03/2027" in reading.text
    assert documents.calls == [base + "edital-3-2026.pdf", base + "retificacao-1-edital-3-2026.pdf"]


def test_page_without_edital_pdf_reads_the_page():
    documents = Documents({})
    reading = read_from_page(page("fapesp_comunicar_ciencia.html", FAPESP), documents)
    assert (reading.origin, reading.reason, reading.anexos, documents.calls) == ("página", reader.REASON_NO_PDF, [], [])
    assert "06/01/2027" in reading.text and "Carta de Serviços" not in reading.text


def test_edital_pdf_down_falls_back_to_the_page(caplog):
    reading = read_from_page(page("fapesc_66_2025.html", FAPESC), Documents({}))
    assert (reading.origin, reading.reason) == ("página", reader.REASON_PDF_DOWN)
    assert "Fluxo contínuo até 30/06/2028" in reading.text and len(reading.anexos) == 7
    assert "PDF do edital inacessível" in caplog.text


def test_scanned_pdf_goes_to_visual_reading():
    reading = read_from_page(page("fapesc_66_2025.html", FAPESC), Documents({FAPESC_PDF: scanned_pdf(3)}))
    assert reading.origin == "documento" and len(reading.visual) == 1
    assert reading.visual[0].url == FAPESC_PDF


def test_page_with_many_editais_is_a_listing():
    documents = Documents({})
    reading = read_from_page(page("pagina_lista_editais.html", "https://www.exemplo.edu.br/editais/"), documents)
    assert (reading.origin, reading.reason, documents.calls) == ("página", reader.REASON_LISTING, [])
    assert len(reading.anexos) == 5


@pytest.mark.parametrize("limit, expected", [(1, 2), (3, 2)])
def test_amendment_limit(limit, expected):
    base = "https://www.exemplo.edu.br/files/"
    documents = Documents({
        base + "edital-3-2026.pdf": text_pdf(EDITAL_TEXT),
        base + "retificacao-1-edital-3-2026.pdf": text_pdf("RETIFICACAO N 1. " * 30),
    })
    read_from_page(page("pagina_com_retificacao.html", EXEMPLO), documents, max_alteracoes=limit)
    assert len(documents.calls) == expected


# ---- desvio pelo Jina fora do gov.br (teste real de 18/12/2026) -----------------------------------------


class _JinaOnly:
    """Fetcher do desvio: devolve o texto como o Jina Reader devolveria um PDF."""

    def __init__(self):
        self.urls = []

    def get_document(self, url):
        self.urls.append(url)
        return SimpleNamespace(text="EDITAL PRPq 09/2026 - PIC-JR. Inscrições até 10/02/2027.", content=None, content_type="")


def _refused(url, timeout, headers):
    import requests as _requests

    raise _requests.ConnectionError("Connection refused")


def test_a_document_outside_gov_br_refused_by_the_host_goes_through_the_jina(monkeypatch):
    # Caso real: a UFMG recusa conexões dos servidores do GitHub; o PDF do PIC Jr 09/2026 não abria.
    url = "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-09_2026-PIC-JR-FAPEMIG.docx.pdf"
    jina = _JinaOnly()
    monkeypatch.setattr(reader.requests, "get", _refused)
    monkeypatch.setattr(reader, "_detour_fetcher", lambda host: jina)
    found = fetch_link(url)
    assert jina.urls == [url]
    assert found.text.startswith("EDITAL PRPq 09/2026") and not found.is_page and found.final_url == url


def test_an_http_error_outside_gov_br_is_not_sent_to_the_jina(monkeypatch):
    import requests as _requests

    def not_found(url, timeout, headers):
        return SimpleNamespace(content=b"", headers={}, raise_for_status=lambda: (_ for _ in ()).throw(_requests.HTTPError("404")))

    jina = _JinaOnly()
    monkeypatch.setattr(reader.requests, "get", not_found)
    monkeypatch.setattr(reader, "_detour_fetcher", lambda host: jina)
    with pytest.raises(_requests.HTTPError):
        fetch_link("https://www.ufmg.br/prpq/nao-existe.pdf")
    assert jina.urls == []


def test_the_detour_fetcher_is_one_per_host_and_starts_in_jina_mode():
    reader._DETOUR_FETCHERS.clear()
    first = reader._detour_fetcher("www.ufmg.br")
    assert reader._detour_fetcher("www.ufmg.br") is first and reader._detour_fetcher("fapemig.br") is not first
    from src.components.sources.govbr_fetcher import MODE_JINA

    assert first.mode == MODE_JINA
    reader._DETOUR_FETCHERS.clear()
