"""
Leitura diária das fontes da comunidade (spec 015).

Cada fonte é uma página de listagem de editais cadastrada em
`registry/fontes_comunidade.json` a partir de uma indicação publicada (ou à
mão). Esta fonte lê todas as ativas, separa os links de edital
(`listing_links.candidate_links`), descarta os já conhecidos e devolve, como
`RawEdital`, só os novos, dentro dos tetos por fonte e por execução. O resto do
caminho é o de sempre: filtro de tema sem IA já aqui, leitura pela IA, regras
de publicação e Sink.

Só lê. A saúde de cada página (`health`) e as fontes a desativar
(`to_disable`) ficam expostas para o fluxo gravar no cadastro.
"""

import logging
from datetime import date
from typing import Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlparse

import requests

from src import community_sources_store as store
from src.core.interfaces import ISource
from src.domain.models import RawEdital
from src.components.sources.comunidade_source import (
    Fetch as FetchDocument,
    build_raw_from_link,
    load_known_links,
)
from src.components.sources.edital_page_reader import fetch_link
from src.components.sources.listing_links import (
    MAX_REDIRECTS,
    candidate_links,
    meta_refresh_target,
    next_page,
    order_by_recency,
)

logger = logging.getLogger(__name__)

SOURCE_NAME = "Fontes da comunidade"
USER_AGENT = "Mozilla/5.0"
BROWSER_TIMEOUT_SEC = 30



class ListingFetcher:
    """
    HTML de uma página de listagem: acesso direto e, se a conexão for recusada,
    o desvio pelo Jina (spec 006). Um `GovBrFetcher` por host, para o bloqueio de
    um site não mandar os outros pelo desvio.
    """

    def __init__(self, source_name: str = SOURCE_NAME) -> None:
        self.source_name = source_name
        self._by_host: Dict[str, object] = {}

    def __call__(self, url: str) -> str:
        html = self._get(url)
        for _ in range(MAX_REDIRECTS):
            target = meta_refresh_target(html, url)
            if not target:
                break
            logger.info("Redirecionamento por meta refresh: %s -> %s", url, target)
            url, html = target, self._get(target)
        return html

    def _get(self, url: str) -> str:
        from src.components.sources.govbr_fetcher import GovBrFetcher

        host = urlparse(url).netloc.lower()
        fetcher = self._by_host.get(host)
        if fetcher is None:
            session = requests.Session()
            session.headers["User-Agent"] = USER_AGENT
            fetcher = GovBrFetcher(direct_session=session, source_name=f"{self.source_name} ({host})")
            self._by_host[host] = fetcher
        return fetcher.get_html(url, listing=False)


def render_with_browser(url: str, timeout: int = BROWSER_TIMEOUT_SEC) -> str:
    """HTML da página depois de montada pelo navegador (sites em JS)."""
    from playwright.sync_api import sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            page = browser.new_page(user_agent=USER_AGENT)
            page.goto(url, timeout=timeout * 1000, wait_until="networkidle")
            return page.content()
        finally:
            browser.close()


def describe_error(exc: Exception) -> str:
    """`rede: <motivo>`, o formato de `ultimo_erro` no cadastro."""
    response = getattr(exc, "response", None)
    if isinstance(exc, requests.HTTPError) and response is not None:
        return f"{store.ERROR_NETWORK_PREFIX}HTTP {response.status_code}"
    reason = getattr(exc, "reason", None)
    if isinstance(reason, str) and reason:
        return f"{store.ERROR_NETWORK_PREFIX}{reason}"
    return f"{store.ERROR_NETWORK_PREFIX}{type(exc).__name__}"


def origin_of(entry: Dict) -> Dict[str, str]:
    """O campo `fonte_comunidade` dos editais desta fonte."""
    return {
        "dominio": entry.get("dominio") or store.domain_of(entry["pagina"]),
        "instituicao": entry.get("instituicao") or "",
        "pagina_editais": entry["pagina"],
    }


class FontesComunidadeSource(ISource[RawEdital]):
    """Lê as páginas das fontes ativas e devolve os editais novos."""

    def __init__(
        self,
        store_path: str = store.DEFAULT_PATH,
        fetch_html: Optional[Callable[[str], str]] = None,
        fetch_document: Optional[FetchDocument] = None,
        render_html: Optional[Callable[[str], str]] = None,
        known_links: Optional[Callable[[], Set[str]]] = None,
        seen: Optional[Set[str]] = None,
        max_links_per_source: Optional[int] = None,
        max_links_per_run: Optional[int] = None,
        max_pages: Optional[int] = None,
        use_browser: Optional[bool] = None,
        today: Optional[date] = None,
    ) -> None:
        self.store_path = store_path
        # Ano atual para a ordem de leitura (spec 016): injetado nos testes.
        self.today = today or date.today()
        self.fetch_html = fetch_html or ListingFetcher()
        if fetch_document is None:
            from src.components.sources.govbr_fetcher import GovBrFetcher

            govbr = GovBrFetcher(source_name=SOURCE_NAME)
            fetch_document = lambda url: fetch_link(url, govbr)  # noqa: E731
        self.fetch_document = fetch_document
        self.render_html = render_html or render_with_browser
        self.known_links = known_links or load_known_links
        self.seen = set(seen or ())
        self.max_links_per_source = max_links_per_source or store.setting(store.MAX_LINKS_PER_SOURCE_ENV)
        self.max_links_per_run = max_links_per_run or store.setting(store.MAX_LINKS_PER_RUN_ENV)
        self.max_pages = max_pages if max_pages is not None else store.setting(store.MAX_PAGES_ENV)
        self.use_browser = store.browser_enabled() if use_browser is None else use_browser

        self.data: store.Registry = {}
        self.last_listing_count = 0
        self.rejections: Dict[str, str] = {}
        self.rejections_short: Dict[str, str] = {}
        self.health: Dict[str, Tuple[bool, str]] = {}
        self.to_disable: Dict[str, str] = {}
        self.deferred_by_cap = 0
        # Páginas com links novos cortados pelo teto por execução: ficam na
        # frente da fila na próxima (rodízio por `ultima_leitura_em`).
        self.starved: Set[str] = set()
        self.read_by_page: Dict[str, List[str]] = {}

    # ---- leitura -------------------------------------------------------------------

    def read(self) -> List[RawEdital]:
        # Cadastro ilegível propaga: o fluxo vira Falha e o arquivo não é regravado.
        self.data = store.load(self.store_path)
        sources = store.active(self.data)
        logger.info("Fontes da comunidade ativas: %s.", len(sources))
        if not sources:
            return []

        known = set(self.known_links()) | self.seen
        budget = self.max_links_per_run
        raw_items: List[RawEdital] = []
        for entry in sources:
            page = entry["pagina"]
            if store.is_covered(page):
                self.to_disable[page] = store.BLOCK_COVERED
                continue
            try:
                links = self._listing(entry)
            except Exception as exc:
                error = describe_error(exc)
                logger.warning("Fonte da comunidade com falha (%s): %s", error, page)
                self.health[page] = (False, error)
                continue
            if not links:
                logger.warning("Fonte da comunidade sem links de edital: %s", page)
                self.health[page] = (False, store.ERROR_EMPTY)
                continue
            self.health[page] = (True, "")
            self.last_listing_count += len(links)

            # Mais novos primeiro (spec 016): o teto vai para os editais recentes.
            new = order_by_recency([link for link in links if link["url"] not in known], self.today.year)
            take = min(len(new), self.max_links_per_source, budget)
            if budget < min(len(new), self.max_links_per_source):
                self.starved.add(page)
            self.deferred_by_cap += len(new) - take
            budget -= take
            logger.info(
                "%s: %s links, %s novos, %s lidos agora.", page, len(links), len(new), take
            )
            for link in new[:take]:
                known.add(link["url"])
                self.read_by_page.setdefault(page, []).append(link["url"])
                raw = self._build(link["url"], entry, link.get("texto") or "")
                if raw is not None:
                    raw_items.append(raw)
        if self.deferred_by_cap:
            logger.info("Links novos deixados para a próxima execução (teto): %s.", self.deferred_by_cap)
        return raw_items

    def _listing(self, entry: Dict) -> List[Dict[str, str]]:
        """Candidatos da página e das seguintes (até o teto); erro da primeira propaga."""
        url = entry["pagina"]
        hint = entry.get("dica") or {}
        html = self.fetch_html(url)
        links = candidate_links(html, url, hint)
        if not links and self.use_browser:
            try:
                html = self.render_html(url)
                links = candidate_links(html, url, hint)
            except Exception as exc:
                logger.warning("Leitura com navegador falhou (%s): %s", type(exc).__name__, url)
        found = {link["url"] for link in links}
        visited = {url}
        current_url, current_html = url, html
        for _ in range(self.max_pages):
            following = next_page(current_html, current_url)
            if not following or following in visited:
                break
            try:
                current_html = self.fetch_html(following)
            except Exception as exc:
                logger.warning("Página seguinte inacessível (%s): %s", type(exc).__name__, following)
                break
            visited.add(following)
            current_url = following
            for link in candidate_links(current_html, current_url, hint):
                if link["url"] not in found:
                    found.add(link["url"])
                    links.append(link)
        return links

    def _build(self, link: str, entry: Dict, link_title: str = "") -> Optional[RawEdital]:
        raw, reason, short = build_raw_from_link(
            link,
            self.fetch_document,
            entry.get("instituicao") or "",
            entry.get("issue") or "",
            community_source=origin_of(entry),
            link_title=link_title,
        )
        if raw is not None:
            return raw
        logger.info("Link recusado sem IA (%s): %s", reason, link)
        if short:
            self.rejections_short[link] = reason
        else:
            self.rejections[link] = reason
        return None

    # ---- números para o fluxo --------------------------------------------------------

    def failed_sources(self) -> str:
        """`dom:rede,dom:vazia` das páginas que falharam nesta execução."""
        parts = []
        for page, (ok, error) in self.health.items():
            if not ok:
                kind = "vazia" if error == store.ERROR_EMPTY else "rede"
                parts.append(f"{store.domain_of(page)}:{kind}")
        return ",".join(parts)
