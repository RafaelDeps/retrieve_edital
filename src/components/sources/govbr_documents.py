"""
Leitura de um documento de edital hospedado no www.gov.br (CAPES; MCTI, spec 021).

O documento vem pelo `GovBrFetcher`: bytes no acesso direto (texto pelo
pdfplumber) ou texto pronto pelo Jina, quando o gov.br recusa a conexão
(GitHub Actions, issue #7). Sem texto, ou com texto de menos, o documento vira
leitura visual (spec 013): com os bytes no acesso direto, só com o link pelo
Jina. Só lê: nada aqui grava em disco.
"""

import logging
from typing import Callable, Optional, Tuple

import requests

from src.components.sources.govbr_fetcher import FetchedDocument, GovBrFetcher
from src.components.transforms import visual_reading
from src.components.transforms.visual_reading import VisualDocument

logger = logging.getLogger(__name__)


def pdfplumber_text(pdf_bytes: bytes) -> str:
    from src.components.transforms.extraction_prompts import extract_text_with_pdfplumber

    return extract_text_with_pdfplumber(pdf_bytes)


def download_govbr_document(fetcher: GovBrFetcher, url: str, source_name: str = "gov.br") -> FetchedDocument:
    """O documento: bytes no acesso direto, texto pelo Jina; vazio quando o download falha."""
    try:
        return fetcher.get_document(url)
    except requests.RequestException as exc:
        logger.error("Error downloading %s file %s: %s", source_name, url, exc)
        return FetchedDocument()


def read_govbr_document(
    fetcher: GovBrFetcher,
    titulo: str,
    url: str,
    pdf_to_text: Callable[[bytes], str] = pdfplumber_text,
    source_name: str = "gov.br",
) -> Tuple[Optional[str], Optional[VisualDocument]]:
    """(texto, leitura visual) de um documento. Texto None: o download falhou."""
    document = download_govbr_document(fetcher, url, source_name)
    return document_reading(document, titulo, url, pdf_to_text, source_name)


def document_reading(
    document: FetchedDocument,
    titulo: str,
    url: str,
    pdf_to_text: Callable[[bytes], str] = pdfplumber_text,
    source_name: str = "gov.br",
) -> Tuple[Optional[str], Optional[VisualDocument]]:
    """(texto, leitura visual) de um documento já baixado. Texto None: não veio nada."""
    if document.text is not None:
        text, pages = document.text, document.pages
    elif document.content:
        try:
            text = pdf_to_text(document.content)
        except Exception as exc:  # PDF corrompido ou que não é PDF
            logger.warning("%s: texto ilegível em %s (%s).", source_name, url, type(exc).__name__)
            text = ""
        pages = visual_reading.pdf_pages(document.content)
    else:
        return None, None
    return text, visual_reading.candidate(titulo, url, text, document.content, pages)
