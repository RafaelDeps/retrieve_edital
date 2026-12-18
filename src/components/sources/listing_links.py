"""
Links de edital numa página de listagem (spec 015, research R6).

Funções puras sobre o HTML: nada de rede. Servem à descoberta da página de editais de
uma indicação (`listing_discovery`: pré-filtro e dica da confirmação pela IA) e à ordem
de leitura dos links dos scrapers indicados (`IndicadaSource`, spec 022); quem acha os
links na leitura diária é o scraper gerado, não esta heurística.

Regras de `candidate_links`:

- URLs relativas resolvidas; âncoras, `mailto:`, `javascript:`, imagens,
  planilhas e compactados descartados;
- links do menu do site (dentro de `nav`, `header` ou `footer`) não contam;
- mesmo host da página: página ou documento; outro host: só documento
  (`.pdf`, `.doc`, `.docx`, `.odt`);
- vocabulário de edital no texto ou na URL ("edital", "chamada", "seleção",
  "programa", "bolsa", "prêmio", "fomento") ou extensão de documento; página
  (não documento) precisa de pelo menos 3 palavras no texto (menus soltos);
- documento de apoio (resultado, anexo, termo…) e alteração (errata,
  retificação) saem: a errata repete um edital já listado. Exceção (spec 017):
  a alteração que cita o número/ano do edital ("Retificação nº 1 do Edital
  3/2026") fica, porque a checagem contra o acervo a junta ao edital original;
- dica da fonte: `seletor_css` (só links dentro do seletor) e `padrao_link`
  (regex que a URL precisa casar);
- página e PDF com o mesmo texto: fica o PDF; sem repetição de URL.
"""

import logging
import re
import unicodedata
from typing import Dict, Iterable, List, Optional, Tuple
from urllib.parse import urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup

from src.components.sources.document_selection import (
    ROLE_ALTERACAO,
    classify_attachment,
    is_supporting_document,
)

logger = logging.getLogger(__name__)

DOCUMENT_EXTENSIONS = (".pdf", ".doc", ".docx", ".odt")
SKIPPED_EXTENSIONS = (
    ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico",
    ".xls", ".xlsx", ".ods", ".csv",
    ".zip", ".rar", ".7z", ".gz", ".tar",
    ".mp3", ".mp4", ".avi", ".mov",
)
SKIPPED_SCHEMES = ("mailto:", "javascript:", "tel:", "data:")
VOCABULARY = ("edital", "chamada", "selecao", "programa", "bolsa", "premio", "fomento")
MENU_TAGS = ("nav", "header", "footer")
MIN_PAGE_LINK_WORDS = 3
# Página que lista chamadas (categoria, "Todas chamadas abertas", "Chamadas em
# andamento") não é um edital: texto no plural sem número nenhum, ou caminho de
# categoria. Teste real na FAPESC (10/12/2026) gastou duas leituras da IA nelas.
LISTING_WORDS = ("editais", "chamadas", "selecoes", "oportunidades", "programas")
LISTING_PATH_PARTS = ("/category/", "/categoria/", "/tag/", "/tags/")
MAX_TEXT_CHARS = 150
NEXT_TEXTS = ("proxima", "proximo", "seguinte", "»", "›", "next")


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def canonical_link(url: str) -> str:
    """URL sem fragmento, com esquema e host minúsculos."""
    parsed = urlparse((url or "").strip())
    return urlunparse(
        (parsed.scheme.lower(), parsed.netloc.lower(), parsed.path or "/", parsed.params, parsed.query, "")
    )


def _host(url: str) -> str:
    host = urlparse(url).netloc.lower()
    return host[4:] if host.startswith("www.") else host


def is_document(url: str) -> bool:
    return urlparse(url).path.lower().endswith(DOCUMENT_EXTENSIONS)


def resolve_link(href: str, base_url: str) -> Optional[str]:
    href = (href or "").strip()
    if not href or href.startswith("#") or href.lower().startswith(SKIPPED_SCHEMES):
        return None
    url = canonical_link(urljoin(base_url, href))
    if urlparse(url).scheme not in ("http", "https"):
        return None
    return url


def _text(anchor) -> str:
    text = anchor.get_text(" ", strip=True) or anchor.get("title") or ""
    return " ".join(text.split())[:MAX_TEXT_CHARS]


def in_menu(anchor) -> bool:
    return any(parent.name in MENU_TAGS for parent in anchor.parents)


def _anchors(soup: BeautifulSoup, hint: Optional[Dict[str, str]]) -> Iterable:
    selector = ((hint or {}).get("seletor_css") or "").strip()
    if not selector:
        return [a for a in soup.find_all("a", href=True) if not in_menu(a)]
    try:
        containers = soup.select(selector)
    except Exception as exc:  # seletor inválido, editado à mão
        logger.warning("Dica seletor_css inválida (%r): %s; lendo a página toda.", selector, exc)
        return [a for a in soup.find_all("a", href=True) if not in_menu(a)]
    return [a for container in containers for a in container.find_all("a", href=True)]


def _link_pattern(hint: Optional[Dict[str, str]]):
    pattern = ((hint or {}).get("padrao_link") or "").strip()
    if not pattern:
        return None
    try:
        return re.compile(pattern)
    except re.error as exc:
        logger.warning("Dica padrao_link inválida (%r): %s; ignorada.", pattern, exc)
        return None


def _is_candidate(url: str, text: str, page_url: str, same_host: bool) -> bool:
    path = urlparse(url).path.lower()
    if path.endswith(SKIPPED_EXTENSIONS):
        return False
    document = is_document(url)
    if not same_host and not document:
        return False
    if canonical_link(url).rstrip("/") == canonical_link(page_url).rstrip("/"):
        return False
    haystack = _plain(f"{text} {urlparse(url).path}")
    has_vocabulary = any(word in haystack for word in VOCABULARY)
    if not (has_vocabulary or document):
        return False
    if not document and len(text.split()) < MIN_PAGE_LINK_WORDS:
        return False
    if not document and _is_listing_link(url, text):
        return False
    if is_supporting_document(text, url) or classify_attachment(text, url) == ROLE_ALTERACAO:
        return _cites_edital(text, url)
    return True


def _cites_edital(text: str, url: str) -> bool:
    """Alteração que diz qual edital altera (spec 017): segue para a leitura."""
    from src.components.transforms.edital_identity import amendment_target

    return amendment_target(text, url) is not None


def _is_listing_link(url: str, text: str) -> bool:
    path = urlparse(url).path.lower()
    if any(part in path for part in LISTING_PATH_PARTS):
        return True
    plain = _plain(text)
    return not any(ch.isdigit() for ch in plain) and any(
        re.search(rf"\b{word}\b", plain) for word in LISTING_WORDS
    )


def candidate_links(html: str, base_url: str, hint: Optional[Dict[str, str]] = None) -> List[Dict[str, str]]:
    """Links de edital da página, na ordem em que aparecem: `[{"url", "texto"}]`."""
    soup = BeautifulSoup(html or "", "html.parser")
    pattern = _link_pattern(hint)
    page_host = _host(base_url)
    found: List[Dict[str, str]] = []
    by_url: Dict[str, int] = {}
    by_text: Dict[str, int] = {}
    for anchor in _anchors(soup, hint):
        url = resolve_link(anchor.get("href"), base_url)
        if url is None or url in by_url:
            continue
        if pattern is not None and not pattern.search(url):
            continue
        text = _text(anchor)
        if not _is_candidate(url, text, base_url, _host(url) == page_host):
            continue
        text_key = _plain(text).strip()
        position = by_text.get(text_key) if text_key else None
        if position is not None and is_document(url) != is_document(found[position]["url"]):
            # Página e PDF com o mesmo texto (o mesmo edital): o PDF fica.
            if is_document(url):
                del by_url[found[position]["url"]]
                found[position] = {"url": url, "texto": text}
                by_url[url] = position
            continue
        by_url[url] = len(found)
        if text_key and position is None:
            by_text[text_key] = len(found)
        found.append({"url": url, "texto": text})
    return found


def next_page(html: str, base_url: str) -> Optional[str]:
    """Link da página seguinte da listagem (`rel="next"` ou "próxima"/"»"), no mesmo host."""
    soup = BeautifulSoup(html or "", "html.parser")
    current = canonical_link(base_url).rstrip("/")
    by_text = None
    for anchor in soup.find_all("a", href=True):
        url = resolve_link(anchor.get("href"), base_url)
        if url is None or _host(url) != _host(base_url) or url.rstrip("/") == current:
            continue
        rel = [value.lower() for value in (anchor.get("rel") or [])]
        if "next" in rel:
            return url
        text = _plain(anchor.get_text(" ", strip=True)).strip()
        if by_text is None and text and any(text == word or text.startswith(word + " ") for word in NEXT_TEXTS):
            by_text = url
    return by_text


META_REFRESH_URL = re.compile(r"url\s*=\s*['\"]?([^'\";]+)", re.IGNORECASE)
MAX_REDIRECTS = 3


def meta_refresh_target(html: str, base_url: str) -> Optional[str]:
    """
    Destino de `<meta http-equiv="refresh" content="0; URL='…'">`, ou None.

    Sites como a FAPESP (fapesp.br/18498) respondem 200 com uma página que só
    redireciona; sem seguir, o coletor lia uma página vazia (teste real da spec
    015, 10/12/2026).
    """
    soup = BeautifulSoup(html or "", "html.parser")
    for meta in soup.find_all("meta"):
        if (meta.get("http-equiv") or "").strip().lower() != "refresh":
            continue
        match = META_REFRESH_URL.search(meta.get("content") or "")
        if match:
            target = resolve_link(match.group(1).strip(), base_url)
            if target and target.rstrip("/") != canonical_link(base_url).rstrip("/"):
                return target
    return None


def links_to(html: str, base_url: str, target_url: str) -> bool:
    """A página tem um link para o endereço indicado (sem diferenciar fragmento)."""
    target = canonical_link(target_url).rstrip("/")
    soup = BeautifulSoup(html or "", "html.parser")
    for anchor in soup.find_all("a", href=True):
        url = resolve_link(anchor.get("href"), base_url)
        if url is not None and url.rstrip("/") == target:
            return True
    return False


def menu_links(html: str, base_url: str, words: Iterable[str]) -> List[str]:
    """
    Links da página (menu incluído) cujo texto tem uma das palavras, no mesmo
    host e na ordem das palavras: usados para achar a lista de editais a partir
    de outra página do site (spec 015, dedução).
    """
    soup = BeautifulSoup(html or "", "html.parser")
    plain_words = [_plain(word) for word in words]
    ranked: Dict[str, int] = {}
    order: List[str] = []
    for anchor in soup.find_all("a", href=True):
        url = resolve_link(anchor.get("href"), base_url)
        if url is None or _host(url) != _host(base_url) or is_document(url):
            continue
        text = _plain(anchor.get_text(" ", strip=True))
        rank = next((i for i, word in enumerate(plain_words) if word in text), None)
        if rank is None:
            continue
        if url not in ranked:
            order.append(url)
            ranked[url] = rank
        else:
            ranked[url] = min(ranked[url], rank)
    return sorted(order, key=lambda url: ranked[url])


# ---- Recência (spec 016): os editais mais novos primeiro no teto diário ----------------

YEAR_PATTERN = re.compile(r"(?<!\d)(19[89]\d|20\d{2})(?!\d)")
# "09/2026", "09_2026", "09-2026", "nº 9/2026": o número antes do ano.
NUMBER_YEAR_PATTERN = re.compile(r"(?<!\d)(\d{1,4})\s*[/_\-.]\s*(19[89]\d|20\d{2})(?!\d)")
TIER_CURRENT, TIER_NO_YEAR, TIER_PAST = 0, 1, 2


def _years(text: str) -> List[int]:
    return [int(y) for y in YEAR_PATTERN.findall(text or "")]


def _link_year(link: Dict[str, str]) -> Optional[int]:
    """Ano do texto do link; senão do nome do arquivo; senão do resto do caminho."""
    path = urlparse(link.get("url") or "").path
    folder, _, filename = path.rpartition("/")
    for source in (link.get("texto") or "", filename, folder):
        years = _years(source)
        if years:
            return max(years)
    return None


def _link_number(link: Dict[str, str], year: Optional[int]) -> int:
    """Número do edital no ano (`09/2026` → 9); 0 sem padrão número/ano."""
    if year is None:
        return 0
    path = urlparse(link.get("url") or "").path
    for source in (link.get("texto") or "", path.rsplit("/", 1)[-1]):
        for number, found_year in NUMBER_YEAR_PATTERN.findall(source):
            if int(found_year) == year:
                return int(number)
    return 0


def recency_key(link: Dict[str, str], position: int, current_year: int) -> Tuple[int, int, int, int]:
    """
    Chave de ordenação: ano atual ou futuro primeiro (mais novo antes), depois os
    sem ano, depois os de anos passados; no mesmo ano, o número do edital maior
    antes; empate, a ordem da página. Nenhum link é descartado pelo ano.
    """
    year = _link_year(link)
    if year is None:
        return (TIER_NO_YEAR, 0, 0, position)
    tier = TIER_CURRENT if year >= current_year else TIER_PAST
    return (tier, -year, -_link_number(link, year), position)


def order_by_recency(links: List[Dict[str, str]], current_year: int) -> List[Dict[str, str]]:
    """Os links na ordem de leitura: mais novos primeiro (spec 016)."""
    keyed = [(recency_key(link, position, current_year), link) for position, link in enumerate(links)]
    return [link for _, link in sorted(keyed, key=lambda pair: pair[0])]
