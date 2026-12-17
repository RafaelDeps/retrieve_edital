"""
Acesso às páginas de listagem de editais (specs 015 e 022).

HTML direto, com o desvio pelo Jina quando a conexão é recusada, e a segunda tentativa com o navegador
para os sites que montam a página por JavaScript.
"""

import logging
from typing import Dict
from urllib.parse import urlparse

import requests

from src.components.sources.listing_links import MAX_REDIRECTS, meta_refresh_target

logger = logging.getLogger(__name__)

SOURCE_NAME = "Fontes da comunidade"
USER_AGENT = "Mozilla/5.0"
BROWSER_TIMEOUT_SEC = 30
ERROR_NETWORK_PREFIX = "rede: "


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
        return f"{ERROR_NETWORK_PREFIX}HTTP {response.status_code}"
    reason = getattr(exc, "reason", None)
    if isinstance(reason, str) and reason:
        return f"{ERROR_NETWORK_PREFIX}{reason}"
    return f"{ERROR_NETWORK_PREFIX}{type(exc).__name__}"
