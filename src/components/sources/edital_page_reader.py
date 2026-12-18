"""
Leitura de um link de edital da comunidade (spec 016).

Indicações (spec 009) e fontes da comunidade (spec 015) às vezes apontam para a
página do edital, e não para o documento. Ler só o texto da página perdia os
anexos e, muitas vezes, o prazo e o cronograma, que estão no PDF (caso real: o
Edital FAPESC 66/2025 saiu com 0 anexos). Aqui:

- `fetch_link` baixa o link e guarda o HTML da página (e o endereço final,
  depois do meta refresh);
- `page_documents` lista os documentos do **conteúdo** da página (sem menu,
  cabeçalho e rodapé);
- `read_from_page` escolhe o edital e as alterações com as regras das fontes
  próprias (`document_selection`, spec 010), lê o PDF (ou como imagem, spec 013)
  e junta tudo com o texto da página numa leitura só. Sem PDF de edital, ou com
  ele fora do ar, a leitura é a do texto da página, como antes.

Só lê: nada aqui grava em disco.
"""

import logging
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup

from src.components.sources.document_selection import (
    ROLE_EDITAL,
    classify_attachment,
    combine_with_visual,
    max_amendments,
    select_documents,
)
from src.components.sources.listing_links import (
    MAX_REDIRECTS,
    in_menu,
    meta_refresh_target,
    resolve_link,
)

logger = logging.getLogger(__name__)

FETCH_TIMEOUT_SEC = 60
USER_AGENT = "Mozilla/5.0"
PAGE_DOCUMENT_EXTENSIONS = {".pdf": "pdf", ".doc": "doc", ".docx": "docx", ".odt": "odt"}
# Mais editais que isso na mesma página: é uma lista de editais, não a página de
# um edital; ler o "mais recente" ali seria ler o edital errado.
MAX_EDITAIS_IN_PAGE = 3

ORIGIN_DOCUMENT = "documento"
ORIGIN_PAGE = "página"
REASON_FROM_PDF = "edital lido pelo PDF"
REASON_NO_PDF = "sem PDF de edital na página"
REASON_PDF_DOWN = "PDF do edital inacessível"
REASON_PDF_NO_TEXT = "PDF do edital sem texto"
REASON_LISTING = "página com vários editais tratada como lista"


@dataclass
class FetchedLink:
    """O que um link devolveu: o PDF (`content`) ou a página (`html`)."""

    content: Optional[bytes] = None
    html: Optional[str] = None
    text: str = ""
    title: str = ""
    final_url: str = ""

    @property
    def is_page(self) -> bool:
        return self.html is not None


@dataclass
class PageReading:
    """Resultado da leitura de uma página de edital."""

    text: str
    anexos: List[Dict[str, str]] = field(default_factory=list)
    visual: List[Any] = field(default_factory=list)
    origin: str = ORIGIN_PAGE
    reason: str = REASON_NO_PDF
    document_text: str = ""  # texto do PDF do edital, quando lido (filtro de tema)


# ---- download ------------------------------------------------------------------------


_DETOUR_FETCHERS: Dict[str, Any] = {}


def _detour_fetcher(host: str):
    """
    O acesso pelo Jina Reader para um host fora do gov.br que recusou a conexão direta: um por host
    na execução, já no modo Jina (o acesso direto acabou de falhar).
    """
    fetcher = _DETOUR_FETCHERS.get(host)
    if fetcher is None:
        from src.components.sources.govbr_fetcher import MODE_JINA, GovBrFetcher

        fetcher = GovBrFetcher(source_name=f"Documentos ({host})")
        fetcher.mode = MODE_JINA
        _DETOUR_FETCHERS[host] = fetcher
    return fetcher


def _fetch_once(url: str, govbr_fetcher=None) -> Tuple[FetchedLink, Optional[str]]:
    """Um acesso: (o que veio, destino do meta refresh ou None)."""
    host = urlparse(url).netloc.lower()
    if host == "www.gov.br" and govbr_fetcher is not None:
        document = govbr_fetcher.get_document(url)
        if document.text is not None:
            # Texto pronto do Jina (spec 006): sem HTML, sem anexos.
            return FetchedLink(text=document.text, final_url=url), None
        content, content_type = document.content, document.content_type
    else:
        try:
            response = requests.get(url, timeout=FETCH_TIMEOUT_SEC, headers={"User-Agent": USER_AGENT})
            response.raise_for_status()
            content, content_type = response.content, (response.headers.get("content-type") or "").lower()
        except (requests.ConnectionError, requests.ConnectTimeout) as exc:
            # Sites que recusam os servidores do GitHub (a UFMG, no teste real de 18/12/2026): o documento
            # vai pelo mesmo desvio do Jina Reader que a página de listagem já usava. Erro HTTP não desvia.
            logger.warning("%s recusou a conexão direta (%s); documento pelo Jina Reader: %s",
                           host, type(exc).__name__, url)
            document = _detour_fetcher(host).get_document(url)
            if document.text is not None:
                return FetchedLink(text=document.text, final_url=url), None
            content, content_type = document.content, document.content_type
    # O Google Drive serve o PDF como application/octet-stream (spec 021): vale a assinatura.
    is_pdf_bytes = isinstance(content, bytes) and content[:5] == b"%PDF-"
    if "pdf" in (content_type or "") or url.lower().split("?")[0].endswith(".pdf") or is_pdf_bytes:
        return FetchedLink(content=content, final_url=url), None
    html = (content or b"").decode("utf-8", errors="replace") if isinstance(content, bytes) else (content or "")
    soup = BeautifulSoup(html, "html.parser")
    target = meta_refresh_target(html, url)
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    text = soup.get_text(" ", strip=True)
    return FetchedLink(html=html, text=text, title=title, final_url=url), target


def fetch_link(url: str, govbr_fetcher=None) -> FetchedLink:
    """
    Baixa o link de um edital. Página que só redireciona por meta refresh é
    seguida (até 3 vezes); `final_url` é o endereço que respondeu. Erro de rede ou
    HTTP propaga.
    """
    for _ in range(MAX_REDIRECTS):
        fetched, target = _fetch_once(url, govbr_fetcher)
        if target is None:
            return fetched
        logger.info("Redirecionamento por meta refresh: %s -> %s", url, target)
        url = target
    fetched, _ = _fetch_once(url, govbr_fetcher)
    return fetched


LegacyFetch = Tuple[Optional[bytes], Optional[str], str]


def as_fetched_link(value: Union[FetchedLink, LegacyFetch], url: str) -> FetchedLink:
    """
    Aceita o formato novo e a tupla antiga `(pdf, texto, título)`. A tupla não
    traz HTML: o link é lido como antes da spec 016, sem anexos.
    """
    if isinstance(value, FetchedLink):
        if not value.final_url:
            value.final_url = url
        return value
    content, text, title = value
    return FetchedLink(content=content, text=text or "", title=title or "", final_url=url)


# ---- documentos da página ---------------------------------------------------------------


def _document_kind(url: str) -> Optional[str]:
    path = urlparse(url).path.lower()
    # O gov.br (Plone) serve o arquivo em ".../edital.pdf/@@display-file/file" (spec 021).
    if "/@@display-file/" in path:
        path = path.split("/@@display-file/", 1)[0]
    for extension, kind in PAGE_DOCUMENT_EXTENSIONS.items():
        if path.endswith(extension):
            return kind
    return None


def page_documents(html: str, base_url: str) -> List[Dict[str, str]]:
    """
    Documentos do conteúdo da página, na ordem em que aparecem:
    `[{"titulo", "link", "tipo"}]`. Fica de fora o que está no menu, no
    cabeçalho e no rodapé (ex.: a "Carta de Serviços" da FAPESP).
    """
    soup = BeautifulSoup(html or "", "html.parser")
    documents: List[Dict[str, str]] = []
    seen = set()
    for anchor in soup.find_all("a", href=True):
        if in_menu(anchor):
            continue
        url = resolve_link(anchor.get("href"), base_url)
        if url is None or url in seen:
            continue
        kind = _document_kind(url)
        if kind is None:
            continue
        seen.add(url)
        title = " ".join(anchor.get_text(" ", strip=True).split()) or url.rsplit("/", 1)[-1]
        documents.append({"titulo": title, "link": url, "tipo": kind})
    return documents


def content_text(html: str) -> str:
    """Texto da página sem scripts, estilos, menu, cabeçalho e rodapé."""
    soup = BeautifulSoup(html or "", "html.parser")
    for element in soup(["script", "style", "nav", "header", "footer"]):
        element.decompose()
    return " ".join(soup.get_text(" ", strip=True).split())


# ---- leitura -----------------------------------------------------------------------------


def _read_document(titulo: str, url: str, fetch_document: Callable[[str], FetchedLink]):
    """(texto, leitura visual) de um documento; texto None quando não deu para baixar."""
    from src.components.transforms import visual_reading
    from src.components.transforms.extraction_prompts import extract_text_with_pdfplumber

    try:
        document = fetch_document(url)
    except Exception as exc:
        logger.warning("Documento inacessível (%s): %s", type(exc).__name__, url)
        return None, None
    if document.content:
        try:
            text = extract_text_with_pdfplumber(document.content)
        except Exception as exc:  # PDF corrompido ou que não é PDF
            logger.warning("Texto ilegível em %s (%s).", url, type(exc).__name__)
            text = ""
        pages = visual_reading.pdf_pages(document.content)
        return text, visual_reading.candidate(titulo, url, text, document.content, pages)
    if document.html is None and document.text:
        # Texto pronto do Jina (gov.br): vale como texto do documento.
        return document.text, visual_reading.candidate(titulo, url, document.text, None, None)
    logger.warning("Documento não é PDF: %s", url)
    return None, None


def _page_only(page_text: str, anexos, reason: str, link: str) -> PageReading:
    if reason == REASON_PDF_DOWN:
        logger.warning("%s; lendo a página: %s", reason, link)
    else:
        logger.info("%s; lendo o texto da página: %s", reason, link)
    return PageReading(text=page_text, anexos=anexos, origin=ORIGIN_PAGE, reason=reason)


def read_from_page(
    fetched: FetchedLink,
    fetch_document: Callable[[str], FetchedLink],
    max_alteracoes: Optional[int] = None,
) -> PageReading:
    """
    Lê a página de um edital pelo documento principal: o edital e as alterações
    (até `max_alteracoes`, padrão `MAX_ALTERACOES_POR_EDITAL`) junto do texto da
    página, numa leitura só. Sem PDF de edital, com ele fora do ar ou sem texto,
    vale o texto da página.
    """
    link = fetched.final_url
    page_text = content_text(fetched.html or "") or fetched.text
    anexos = page_documents(fetched.html or "", link)
    pdfs = [document for document in anexos if document["tipo"] == "pdf"]
    editais = [d for d in pdfs if classify_attachment(d["titulo"], d["link"]) == ROLE_EDITAL]
    if len(editais) > MAX_EDITAIS_IN_PAGE:
        return _page_only(page_text, anexos, REASON_LISTING, link)
    original, alteracoes = select_documents(pdfs, newest_first=False, limit=max_alteracoes or max_amendments())
    if original is None:
        return _page_only(page_text, anexos, REASON_NO_PDF, link)

    text, visual = _read_document(original["titulo"], original["link"], fetch_document)
    if text is None:
        return _page_only(page_text, anexos, REASON_PDF_DOWN, link)
    if not text.strip() and not visual:
        return _page_only(page_text, anexos, REASON_PDF_NO_TEXT, link)

    parts = [(original["titulo"], text, visual)]
    for alteracao in alteracoes:
        amendment_text, amendment_visual = _read_document(alteracao["titulo"], alteracao["link"], fetch_document)
        if (amendment_text and amendment_text.strip()) or amendment_visual:
            parts.append((alteracao["titulo"], amendment_text or "", amendment_visual))
    combined, used, visual_documents = combine_with_visual(parts, page_text)
    logger.info("Edital lido pelo PDF (%s alteração(ões)): %s", used, link)
    return PageReading(
        text=combined,
        anexos=anexos,
        visual=list(visual_documents),
        origin=ORIGIN_DOCUMENT,
        reason=REASON_FROM_PDF,
        document_text=text,
    )
