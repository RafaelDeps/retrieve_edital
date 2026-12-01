"""
Leitura visual de documentos sem texto (spec 013).

PDF escaneado é só imagem: o pdfplumber (ou o Jina) não acha texto, e o prazo se
perdia num erro de leitura eterno. A IA lê o documento como imagem, na mesma
chamada da extração: com o arquivo em mãos, o PDF vai junto; sem ele (gov.br no
CI), a IA busca o link ela mesma. Aqui ficam só as regras: quando entra e os
limites.
"""

import io
import logging
import os
from dataclasses import dataclass
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

MIN_CHARS_PER_PAGE_ENV = "LEITURA_VISUAL_MIN_CARACTERES_POR_PAGINA"
MAX_PAGES_ENV = "LEITURA_VISUAL_MAX_PAGINAS"
MAX_MB_ENV = "LEITURA_VISUAL_MAX_MB"
MAX_PER_RUN_ENV = "LEITURA_VISUAL_MAX_POR_EXECUCAO"
DEFAULT_MIN_CHARS_PER_PAGE = 200
DEFAULT_MAX_PAGES = 60
DEFAULT_MAX_MB = 20
DEFAULT_MAX_PER_RUN = 10

REASON_NO_TEXT = "sem texto"
REASON_LITTLE_TEXT = "texto de menos"
LIMIT_PAGES = "páginas demais"
LIMIT_SIZE = "documento grande demais"
VIA_ATTACHMENT = "anexo"
VIA_LINK = "link"
MARKER = "(lido como imagem: {via} {n})"


@dataclass
class VisualDocument:
    """Um documento que a IA vai ler como imagem."""

    titulo: str
    url: str
    content: Optional[bytes]
    paginas: Optional[int]
    motivo: str


def via(doc: VisualDocument) -> str:
    return VIA_ATTACHMENT if doc.content else VIA_LINK


def markers(docs: List[VisualDocument]) -> List[str]:
    """"(lido como imagem: anexo N)" ou "(… link N)", na ordem em que a IA os recebe."""
    counts = {VIA_ATTACHMENT: 0, VIA_LINK: 0}
    result = []
    for doc in docs:
        kind = via(doc)
        counts[kind] += 1
        result.append(MARKER.format(via=kind, n=counts[kind]))
    return result


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    try:
        value = int(raw) if raw and raw.strip() else default
    except ValueError:
        value = default
    return value if value > 0 else default


def min_chars_per_page() -> int:
    return _env_int(MIN_CHARS_PER_PAGE_ENV, DEFAULT_MIN_CHARS_PER_PAGE)


def max_pages() -> int:
    return _env_int(MAX_PAGES_ENV, DEFAULT_MAX_PAGES)


def max_bytes() -> int:
    return _env_int(MAX_MB_ENV, DEFAULT_MAX_MB) * 1024 * 1024


def max_per_run() -> int:
    return _env_int(MAX_PER_RUN_ENV, DEFAULT_MAX_PER_RUN)


def reason_for_visual(text: Optional[str], pages: Optional[int] = None) -> str:
    """"" (texto suficiente), "sem texto" ou "texto de menos"."""
    chars = len((text or "").strip())
    if chars == 0:
        return REASON_NO_TEXT
    limit = min_chars_per_page() * (pages if pages and pages > 0 else 1)
    return REASON_LITTLE_TEXT if chars < limit else ""


def within_limits(content: Optional[bytes], pages: Optional[int]) -> Tuple[bool, str]:
    if pages is not None and pages > max_pages():
        return False, LIMIT_PAGES
    if content is not None and len(content) > max_bytes():
        return False, LIMIT_SIZE
    return True, ""


def pdf_pages(content: Optional[bytes]) -> Optional[int]:
    """Número de páginas do PDF; None se não der para abrir."""
    if not content:
        return None
    try:
        import pdfplumber

        with pdfplumber.open(io.BytesIO(content)) as pdf:
            return len(pdf.pages)
    except Exception:
        return None


def candidate(
    titulo: str, url: str, text: Optional[str], content: Optional[bytes], pages: Optional[int]
) -> Optional[VisualDocument]:
    """
    O documento como leitura visual, ou None (texto suficiente, ou acima dos tetos).

    "Texto de menos" só vale com o número de páginas conhecido: sem ele, o texto
    lido vale como está.
    """
    motivo = reason_for_visual(text, pages)
    if motivo == REASON_LITTLE_TEXT and pages is None:
        return None
    if not motivo:
        return None
    ok, why = within_limits(content, pages)
    if not ok:
        logger.warning("Leitura visual recusada (%s): %s", why, titulo or url)
        return None
    return VisualDocument(titulo, url, content, pages, motivo)
