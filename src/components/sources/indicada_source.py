"""
Leitura diária dos scrapers indicados e aprovados (spec 022).

O scraper gerado por IA é só uma função que acha os links de edital de uma página (`extrair_links`) e,
opcionalmente, a página seguinte (`proxima_pagina`). Esta fonte, escrita e revisada por pessoas, faz o
resto: busca a página (com o desvio do Jina e a segunda tentativa com o navegador, como na spec 015),
roda a função **no isolamento** (`src.indicadas.sandbox`, o arquivo nunca é importado aqui), descarta os
links já conhecidos, respeita os tetos, ordena do mais novo para o mais antigo (spec 016) e monta o
`RawEdital` pelo caminho comum (`build_raw_from_link`). O filtro de tema, a leitura pela IA, o prazo e a
checagem contra o acervo ficam no Transform.

Só lê. A saúde de cada scraper (`health`) e o resumo ficam expostos para o fluxo gravar no registro.
"""

import logging
from datetime import date
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from src import indicadas_store as store
from src.components.sources.comunidade_source import Fetch as FetchDocument
from src.components.sources.comunidade_source import build_raw_from_link, load_known_links
from src.components.sources.edital_page_reader import fetch_link
from src.components.sources.listing_fetcher import (
    ListingFetcher,
    describe_error,
    render_with_browser,
)
from src.components.sources.listing_links import order_by_recency
from src.core.interfaces import ISource
from src.domain.models import RawEdital
from src.indicadas import sandbox
from src.indicadas.discovery import Scraper

logger = logging.getLogger(__name__)

SOURCE_NAME = "Fontes indicadas"
MISSING_FUNCTION = "falta a função"


class ScraperError(Exception):
    """O scraper falhou no isolamento (erro, tempo, resultado inválido)."""


class IndicadaSource(ISource[RawEdital]):
    """Lê as páginas dos scrapers aprovados e devolve os editais novos."""

    def __init__(
        self,
        scrapers: Sequence[Scraper],
        fetch_html: Optional[Callable[[str], str]] = None,
        fetch_document: Optional[FetchDocument] = None,
        render_html: Optional[Callable[[str], str]] = None,
        known_links: Optional[Callable[[], Set[str]]] = None,
        seen: Optional[Set[str]] = None,
        run_function: Optional[Callable[..., sandbox.SandboxResult]] = None,
        max_links_per_source: Optional[int] = None,
        max_links_per_run: Optional[int] = None,
        max_pages: Optional[int] = None,
        use_browser: Optional[bool] = None,
        today: Optional[date] = None,
    ) -> None:
        self.scrapers = list(scrapers)
        self.today = today or date.today()
        self.fetch_html = fetch_html or ListingFetcher(SOURCE_NAME)
        if fetch_document is None:
            from src.components.sources.govbr_fetcher import GovBrFetcher

            govbr = GovBrFetcher(source_name=SOURCE_NAME)
            fetch_document = lambda url: fetch_link(url, govbr)  # noqa: E731
        self.fetch_document = fetch_document
        self.render_html = render_html or render_with_browser
        self.known_links = known_links or load_known_links
        self.seen = set(seen or ())
        self.run_function = run_function or sandbox.run_function
        self.max_links_per_source = max_links_per_source or store.setting(store.MAX_LINKS_PER_SOURCE_ENV)
        self.max_links_per_run = max_links_per_run or store.setting(store.MAX_LINKS_PER_RUN_ENV)
        self.max_pages = max_pages if max_pages is not None else store.setting(store.MAX_PAGES_ENV)
        self.use_browser = store.browser_enabled() if use_browser is None else use_browser

        self.last_listing_count = 0
        self.rejections: Dict[str, str] = {}
        self.rejections_short: Dict[str, str] = {}
        self.health: Dict[str, Tuple[bool, str]] = {}
        self.deferred_by_cap = 0
        # Scrapers com links novos cortados pelo teto por execução: ficam na frente na próxima.
        self.starved: Set[str] = set()
        self.read_by_source: Dict[str, List[str]] = {}

    # ---- leitura -------------------------------------------------------------------

    def read(self) -> List[RawEdital]:
        logger.info("Scrapers indicados ativos: %s.", len(self.scrapers))
        known = set(self.known_links()) | self.seen
        budget = self.max_links_per_run
        raw_items: List[RawEdital] = []
        for scraper in self.scrapers:
            try:
                links = self._listing(scraper)
            except ScraperError as exc:
                error = f"{store.ERROR_SCRAPER_PREFIX}{exc}"
                logger.warning("Scraper com falha (%s): %s", error, scraper.fonte_key)
                self.health[scraper.fonte_key] = (False, error)
                continue
            except Exception as exc:
                error = describe_error(exc)
                logger.warning("Fonte indicada com falha (%s): %s", error, scraper.pagina)
                self.health[scraper.fonte_key] = (False, error)
                continue
            if not links:
                logger.warning("Scraper sem links de edital: %s", scraper.pagina)
                self.health[scraper.fonte_key] = (False, store.ERROR_EMPTY)
                continue
            self.health[scraper.fonte_key] = (True, "")
            self.last_listing_count += len(links)

            # Mais novos primeiro (spec 016): o teto vai para os editais recentes.
            new = order_by_recency([link for link in links if link["url"] not in known], self.today.year)
            take = min(len(new), self.max_links_per_source, budget)
            if budget < min(len(new), self.max_links_per_source):
                self.starved.add(scraper.fonte_key)
            self.deferred_by_cap += len(new) - take
            budget -= take
            logger.info("%s: %s links, %s novos, %s lidos agora.", scraper.pagina, len(links), len(new), take)
            for link in new[:take]:
                known.add(link["url"])
                self.read_by_source.setdefault(scraper.fonte_key, []).append(link["url"])
                raw = self._build(link["url"], scraper, link.get("texto") or "")
                if raw is not None:
                    raw_items.append(raw)
        if self.deferred_by_cap:
            logger.info("Links novos deixados para a próxima execução (teto): %s.", self.deferred_by_cap)
        return raw_items

    def _links_of_page(self, scraper: Scraper, url: str, html: str) -> List[Dict[str, str]]:
        result = self.run_function(scraper.path, sandbox.LINKS_FUNCTION, html, url)
        if not result.ok:
            raise ScraperError(result.erro)
        return list(result.resultado)

    def _next_page(self, scraper: Scraper, url: str, html: str) -> Optional[str]:
        result = self.run_function(scraper.path, sandbox.NEXT_PAGE_FUNCTION, html, url)
        if not result.ok:
            if MISSING_FUNCTION in result.erro:
                return None
            raise ScraperError(result.erro)
        return result.resultado

    def _listing(self, scraper: Scraper) -> List[Dict[str, str]]:
        """Links da página e das seguintes (até o teto); erro da primeira propaga."""
        url = scraper.pagina
        html = self.fetch_html(url)
        links = self._links_of_page(scraper, url, html)
        if not links and self.use_browser:
            try:
                html = self.render_html(url)
                links = self._links_of_page(scraper, url, html)
            except ScraperError:
                raise
            except Exception as exc:
                logger.warning("Leitura com navegador falhou (%s): %s", type(exc).__name__, url)
        found = {link["url"] for link in links}
        visited = {url}
        current_url, current_html = url, html
        for _ in range(self.max_pages):
            following = self._next_page(scraper, current_url, current_html)
            if not following or following in visited:
                break
            try:
                current_html = self.fetch_html(following)
            except Exception as exc:
                logger.warning("Página seguinte inacessível (%s): %s", type(exc).__name__, following)
                break
            visited.add(following)
            current_url = following
            for link in self._links_of_page(scraper, current_url, current_html):
                if link["url"] not in found:
                    found.add(link["url"])
                    links.append(link)
        return links

    def _build(self, link: str, scraper: Scraper, link_title: str = "") -> Optional[RawEdital]:
        raw, reason, short = build_raw_from_link(
            link,
            self.fetch_document,
            scraper.orgao,
            "",
            community_source=origin_of(scraper),
            link_title=link_title,
        )
        if raw is not None:
            raw.raw_fonte_key = scraper.fonte_key
            raw.raw_ambito_geografico = scraper.ambito
            return raw
        logger.info("Link recusado sem IA (%s): %s", reason, link)
        if short:
            self.rejections_short[link] = reason
        else:
            self.rejections[link] = reason
        return None

    # ---- números para o fluxo --------------------------------------------------------

    def failed_sources(self) -> str:
        """`dom:rede,dom:vazia,dom:erro` dos scrapers que falharam nesta execução."""
        by_key = {scraper.fonte_key: scraper for scraper in self.scrapers}
        parts = []
        for key, (ok, error) in self.health.items():
            if ok:
                continue
            if error == store.ERROR_EMPTY:
                kind = "vazia"
            elif error.startswith(store.ERROR_SCRAPER_PREFIX):
                kind = "erro"
            else:
                kind = "rede"
            parts.append(f"{store.domain_of(by_key[key].pagina)}:{kind}")
        return ",".join(parts)


def origin_of(scraper: Scraper) -> Dict[str, str]:
    """O campo aditivo `fonte_comunidade` dos editais desta fonte (mantido da spec 015)."""
    return {
        "dominio": store.domain_of(scraper.pagina),
        "instituicao": scraper.orgao,
        "pagina_editais": scraper.pagina,
    }
