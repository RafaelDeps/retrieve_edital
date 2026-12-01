"""
Enriquecimento sob demanda do documento principal do edital (feature 001, FR-017).

Consulta o PDF principal (e rerratificações) apenas para os editais selecionados
na recomendação semanal quando a descrição já coletada não traz detalhes
editoriais suficientes (valores, linhas/grupos, prazo de execução ou e-mail de
dúvidas). Em qualquer falha de rede ou leitura de PDF, registra aviso e devolve
string vazia sem bloquear a recomendação.
"""

import io
import logging
import re
from typing import Callable, Optional, Sequence

import requests

from src.components.sources.document_selection import combine_texts, select_documents

logger = logging.getLogger(__name__)

DOWNLOAD_TIMEOUT_SEC = 30
MAX_DOCUMENT_CHARS = 35_000
MAX_PDF_PAGES = 30

_MONEY_PATTERN = re.compile(r"(?:R\$|US\$|€|EUR|milh[õo]es|mil\b|\bmi\b)", re.IGNORECASE)
_DURATION_PATTERN = re.compile(r"\b\d+\s*(?:meses|anos)\b", re.IGNORECASE)
_LINES_PATTERN = re.compile(r"\b(?:grupo|linha|eixo|faixa|tema)\s*\d+", re.IGNORECASE)
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def needs_document_enrichment(edital: dict) -> bool:
    """True quando há anexos PDF e faltam detalhes editoriais na descrição já coletada."""
    anexos = edital.get("anexos") or []
    has_pdf = any(
        isinstance(a, dict)
        and (a.get("link") or "").strip()
        and (a.get("tipo") or "pdf").lower() != "formato aberto"
        for a in anexos
    )
    if not has_pdf:
        return False
    desc = str(edital.get("descrição") or "")
    has_money = bool(_MONEY_PATTERN.search(desc))
    has_duration = bool(_DURATION_PATTERN.search(desc))
    has_lines = bool(_LINES_PATTERN.search(desc))
    has_email = bool(_EMAIL_PATTERN.search(desc))
    return not (has_money and (has_duration or has_lines) and has_email)


def extract_pdf_text(pdf_bytes: bytes, max_pages: int = MAX_PDF_PAGES) -> str:
    """Extrai texto localmente de bytes de PDF usando pdfplumber."""
    import pdfplumber

    chunks = []
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page in pdf.pages[:max_pages]:
            text = (page.extract_text() or "").strip()
            if text:
                chunks.append(text)
    return "\n\n".join(chunks)


def fetch_main_document_text(
    edital: dict,
    session=None,
    pdf_extractor: Optional[Callable[[bytes], str]] = None,
    timeout: int = DOWNLOAD_TIMEOUT_SEC,
    max_chars: int = MAX_DOCUMENT_CHARS,
) -> str:
    """
    Seleciona o edital principal (+ alterações), baixa o PDF sob demanda e extrai
    o texto limitado a `max_chars`. Devolve "" se não for necessário ou em falha.
    """
    if not needs_document_enrichment(edital):
        return ""

    anexos: Sequence[dict] = edital.get("anexos") or []
    newest_first = (edital.get("fonte_key") or "").lower() == "capes"
    original, amendments = select_documents(anexos, newest_first=newest_first)
    if not original:
        return ""

    http = session or requests
    extractor = pdf_extractor or extract_pdf_text

    def _download_part(att: dict) -> Optional[tuple]:
        url = (att.get("link") or "").strip()
        title = (att.get("titulo") or "Edital").strip()
        if not url:
            return None
        try:
            resp = http.get(url, timeout=timeout)
            resp.raise_for_status()
            text = extractor(resp.content)
            return (title, text) if (text or "").strip() else None
        except Exception as exc:  # noqa: BLE001 - falha de PDF nunca pode travar o envio
            logger.warning("Enriquecimento sob demanda falhou para %s (%s): %s", title, type(exc).__name__, exc)
            return None

    orig_part = _download_part(original)
    if not orig_part:
        return ""
    amend_parts = [part for att in amendments if (part := _download_part(att))]
    combined, _ = combine_texts(orig_part, amend_parts, max_chars=max_chars)
    return combined[:max_chars]
