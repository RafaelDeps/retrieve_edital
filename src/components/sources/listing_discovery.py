"""
Descoberta da página de editais de uma indicação publicada (spec 015, R4).

1. **Campo do formulário** ("Página de editais da instituição"): se for uma URL
   válida, é a única candidata.
2. **Dedução** (campo vazio): os diretórios acima do link do edital, do mais
   próximo para a raiz, e a raiz do site; das páginas buscadas, os links do
   menu com "editais", "chamadas" ou "seleções" (um nível só) entram na frente
   da fila.
3. **Pré-filtro sem IA**: a candidata precisa de pelo menos 2 links de edital
   (`listing_links.candidate_links`); na dedução, também precisa apontar para o
   edital indicado.
4. **Confirmação pela IA** (`confirm_listing_page`), com teto por indicação.

Tetos: páginas buscadas (`FONTES_COMUNIDADE_MAX_CANDIDATAS`) e confirmações
(`FONTES_COMUNIDADE_MAX_CONFIRMACOES`). IA indisponível deixa a página
`pendente`, sem esperar cota.
"""

import logging
import os
from collections import deque
from dataclasses import dataclass
from typing import Callable, List, Optional
from urllib.parse import urlparse, urlunparse

from bs4 import BeautifulSoup

from src import community_sources_store as store
from src.components.sources.comunidade_source import is_valid_url
from src.components.sources.listing_links import candidate_links, links_to, menu_links
from src.components.transforms.extraction_prompts import LISTING_MAX_LINKS
from src.components.transforms.extraction_service import AIUnavailableError

logger = logging.getLogger(__name__)

MIN_CANDIDATE_LINKS = 2
MENU_WORDS = ("editais", "chamadas", "seleções")
# Pastas de arquivos não são lista de editais: buscá-las só gastaria o teto.
STORAGE_SEGMENTS = frozenset({
    "wp-content", "uploads", "files", "file", "arquivos", "arquivo", "documentos", "docs",
    "media", "midia", "download", "downloads", "anexos", "static", "assets", "@@display-file",
})

REASON_NOT_FOUND = "sem página de editais confirmada"
REASON_GENERIC = "link em host genérico, sem página informada"


@dataclass(frozen=True)
class DiscoveryResult:
    page: Optional[str]
    descoberta: str
    motivo: str = ""
    pendente: bool = False
    # Spec 018: chamadas de IA usadas e "nenhuma página candidata abriu".
    confirmations: int = 0
    unreachable: bool = False


def directory_pages(edital_link: str) -> List[str]:
    """Diretórios acima do link, do mais próximo para a raiz (sem pastas de arquivos e sem a raiz)."""
    parsed = urlparse(edital_link)
    segments = [segment for segment in parsed.path.split("/") if segment]
    if segments:
        segments = segments[:-1]  # o próprio edital (arquivo ou página)
    pages = []
    for size in range(len(segments), 0, -1):
        folder = segments[:size]
        if any(segment.lower() in STORAGE_SEGMENTS for segment in folder):
            continue
        path = "/" + "/".join(folder) + "/"
        pages.append(urlunparse((parsed.scheme, parsed.netloc.lower(), path, "", "", "")))
    return pages


def root_page(edital_link: str) -> str:
    parsed = urlparse(edital_link)
    return urlunparse((parsed.scheme, parsed.netloc.lower(), "/", "", "", ""))


def _title(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    return soup.title.get_text(" ", strip=True) if soup.title else ""


def discover_listing(
    edital_link: str,
    form_page: str,
    fetch_html: Callable[[str], str],
    extraction_service,
    blocked: Optional[Callable[[str], Optional[str]]] = None,
    environ=os.environ,
    max_confirmations: Optional[int] = None,
) -> DiscoveryResult:
    """
    Acha e confirma a página de editais do edital indicado.

    `blocked(página)` devolve o motivo de uma página não poder virar fonte
    (coberta, duplicada…); essas não são buscadas nem mandadas à IA.
    """
    form_page = (form_page or "").strip()
    if is_valid_url(form_page):
        descoberta, deduced = store.DISCOVERY_FORM, False
        queue = deque([store.canonical_page(form_page)])
    else:
        descoberta, deduced = store.DISCOVERY_DEDUCTION, True
        if store.is_generic(edital_link):
            return DiscoveryResult(None, descoberta, REASON_GENERIC)
        queue = deque(directory_pages(edital_link) + [root_page(edital_link)])
    expandable = set(queue) if deduced else set()

    max_fetches = store.setting(store.MAX_CANDIDATES_ENV, environ)
    if max_confirmations is None:
        max_confirmations = store.setting(store.MAX_CONFIRMATIONS_ENV, environ)
    visited, fetches, confirmations, opened = set(), 0, 0, 0
    reason = REASON_NOT_FOUND
    while queue and fetches < max_fetches:
        page = queue.popleft()
        identity = store.page_identity(page)
        if identity in visited:
            continue
        visited.add(identity)
        block = blocked(page) if blocked else None
        if block:
            logger.info("Página candidata descartada (%s): %s", block, page)
            reason = block
            continue
        fetches += 1
        try:
            html = fetch_html(page)
        except Exception as exc:
            logger.info("Página candidata inacessível (%s): %s", type(exc).__name__, page)
            continue
        opened += 1
        if page in expandable:
            for link in reversed(menu_links(html, page, MENU_WORDS)):
                queue.appendleft(link)
        links = candidate_links(html, page)
        if len(links) < MIN_CANDIDATE_LINKS:
            logger.info("Página candidata com %s link(s) de edital: %s", len(links), page)
            continue
        if deduced and not links_to(html, page, edital_link):
            logger.info("Página candidata não aponta para o edital indicado: %s", page)
            continue
        if confirmations >= max_confirmations:
            reason = "teto de confirmações"
            break
        confirmations += 1
        texts = [link["texto"] for link in links][:LISTING_MAX_LINKS]
        try:
            answer = extraction_service.confirm_listing_page(page, _title(html), texts)
        except AIUnavailableError as exc:
            logger.warning("Confirmação adiada (IA indisponível: %s): %s", exc.reason, page)
            return DiscoveryResult(store.canonical_page(page), descoberta, store.PENDING_AI, True, confirmations)
        if answer.get("e_lista_de_editais"):
            logger.info("Página de editais confirmada (%s): %s", descoberta, page)
            return DiscoveryResult(store.canonical_page(page), descoberta, confirmations=confirmations)
        reason = f"não é lista de editais ({answer.get('motivo') or 'sem motivo'})"
        logger.info("Página candidata recusada pela IA (%s): %s", reason, page)
    return DiscoveryResult(None, descoberta, reason, confirmations=confirmations, unreachable=fetches > 0 and opened == 0)
