"""
MCTI como fonte própria (spec 021).

A página oficial de editais do MCTI pede login, e "Editais e Comunicados" está
parada desde 2024. As chamadas saem como **notícias** em
`acompanhe-o-mcti/noticias` (Plone, 30 por página, `?b_start:int=N`). Esta fonte:

1. lê a listagem, das mais novas para as mais antigas, até a primeira notícia mais
   antiga que a janela (`MCTI_JANELA_MESES`, padrão 6);
2. abre só as notícias de edital (chapéu, título ou linha fina com "edital",
   "chamada" ou "chamamento"), sem IA;
3. acha no corpo da notícia os links do edital: documentos (PDF, `@@display-file`
   do gov.br, arquivo do Google Drive) e páginas de edital. Não contam a página
   inicial de órgão, redes, outras notícias, links de rastreio e o visualizador do
   Acrobat;
4. pula a notícia quando algum link de edital está no site do CNPq ou da Finep, ou
   quando o título cita a chamada como deles: as fontes próprias desses órgãos já
   a coletam. O motivo vai para `rejections` (índice de recusados, 7 dias);
5. sem link do edital, não cria nada: a notícia volta na execução seguinte;
6. lê cada documento ainda não processado (até `MCTI_MAX_EDITAIS` por execução)
   pelos caminhos que já existem: documento do gov.br como na CAPES, página de
   edital pelo `edital_page_reader` (spec 016).

O `link` do edital é o endereço do documento (ou da página do edital), não o da
notícia (identidade da spec 019). Todo acesso ao www.gov.br passa pelo
`GovBrFetcher` (desvio pelo Jina no GitHub Actions, issue #7). Só lê.
"""

import logging
import os
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Callable, Dict, List, Mapping, Optional, Set, Tuple
from urllib.parse import parse_qs, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from src.components.sources import edital_page_reader as page_reader
from src.components.sources.document_selection import (
    ROLE_EDITAL,
    classify_attachment,
    combine_with_visual,
    select_documents,
)
from src.components.sources.govbr_documents import document_reading, pdfplumber_text, read_govbr_document
from src.components.sources.govbr_fetcher import FetchedDocument, GovBrFetcher
from src.core.interfaces import ISource
from src.domain.models import RawEdital

logger = logging.getLogger(__name__)

SOURCE_NAME = "MCTI"
FONTE_KEY = "mcti"
AGENCY = "MCTI"
MCTI_NEWS_URL = "https://www.gov.br/mcti/pt-br/acompanhe-o-mcti/noticias"
PAGE_SIZE = 30
WINDOW_ENV = "MCTI_JANELA_MESES"
MAX_PAGES_ENV = "MCTI_MAX_PAGINAS"
MAX_EDITAIS_ENV = "MCTI_MAX_EDITAIS"
DEFAULT_WINDOW_MONTHS = 6
DEFAULT_MAX_PAGES = 20
DEFAULT_MAX_EDITAIS = 10
DESCRIPTION_MAX_CHARS = 1500

EXECUTOR_CNPQ = "cnpq"
EXECUTOR_FINEP = "finep"
REASON_EXECUTOR = {EXECUTOR_CNPQ: "executada pelo CNPq", EXECUTOR_FINEP: "executada pela Finep"}
READ_FAILURE_DOWNLOAD = "download falhou"
READ_FAILURE_NO_TEXT = "documento sem texto"

KIND_DOCUMENT = "documento"
KIND_PAGE = "pagina"

_DATE = re.compile(r"\b(\d{2})/(\d{2})/(\d{4})\b")
_NUMBER_YEAR = re.compile(r"\d{1,4}\s*/\s*20\d{2}")
_EDITAL_NEWS = re.compile(r"\bedita(?:l|is)\b|\bchamadas?\b|\bchamamentos?\b")
_EDITAL_PAGE_WORDS = re.compile(r"edita|chamad|chamament|selec|inscric|regulament")
_DOCUMENT_EXTENSIONS = (".pdf", ".doc", ".docx", ".odt")
_DRIVE_FILE = re.compile(r"^/file/d/([\w-]+)")
_IGNORED_HOST_PARTS = (
    "facebook.com", "twitter.com", "x.com", "linkedin.com", "whatsapp.com", "instagram.com",
    "youtube.com", "flickr.com", "safelinks.protection.outlook.com", "acrobat.adobe.com",
)
_CNPQ_TITLE = re.compile(r"\bchamada (?:publica )?cnpq\b|\bcnpq\s*/\s*mcti\b|\bmcti\s*/\s*cnpq\b|"
                         r"\bmcti e (?:o )?cnpq\b|\bcnpq (?:investe|lanca|abre|divulga|apoia|publica)\b|\bdo cnpq\b")
_FINEP_TITLE = re.compile(r"\bchamada (?:publica )?finep\b|\bfinep\s*/\s*mcti\b|\bmcti\s*/\s*finep\b|"
                          r"\bmcti e (?:a )?finep\b|\bfinep (?:investe|lanca|abre|divulga|apoia|publica)\b|\bda finep\b")


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower().split())


def _env_int(environ: Mapping[str, str], name: str, default: int) -> int:
    raw = (environ.get(name) or "").strip()
    try:
        value = int(raw) if raw else default
    except ValueError:
        return default
    return value if value > 0 else default


# ---- listagem ----------------------------------------------------------------------------------


@dataclass
class NoticiaMCTI:
    url: str
    titulo: str
    data: date
    chapeu: str = ""
    linha_fina: str = ""

    @property
    def resumo(self) -> str:
        return " ".join(x for x in (self.chapeu, self.titulo, self.linha_fina) if x)


def parse_listing(html: str, base_url: str = MCTI_NEWS_URL) -> List[NoticiaMCTI]:
    """As notícias de uma página da listagem, na ordem do site. Itens sem título ou data ficam de fora."""
    soup = BeautifulSoup(html or "", "html.parser")
    noticias = []
    for item in soup.select("article.tileItem"):
        anchor = item.select_one("h2.tileHeadline a[href]")
        titulo = " ".join(anchor.get_text(" ", strip=True).split()) if anchor else ""
        byline = item.select_one(".documentByLine")
        match = _DATE.search(byline.get_text(" ", strip=True) if byline else item.get_text(" ", strip=True))
        if not anchor or not titulo or not match:
            logger.info("MCTI: item da listagem sem título ou data ignorado.")
            continue
        day, month, year = (int(x) for x in match.groups())
        chapeu = item.select_one(".subtitle")
        linha = item.select_one(".description")
        noticias.append(NoticiaMCTI(
            url=urljoin(base_url, anchor["href"].strip()),
            titulo=titulo,
            data=date(year, month, day),
            chapeu=" ".join(chapeu.get_text(" ", strip=True).split()) if chapeu else "",
            linha_fina=" ".join(linha.get_text(" ", strip=True).split()) if linha else "",
        ))
    return noticias


def window_start(today: date, months: int) -> date:
    month_index = today.year * 12 + (today.month - 1) - months
    year, month = divmod(month_index, 12)
    month += 1
    for day in (today.day, 30, 29, 28):
        try:
            return date(year, month, day)
        except ValueError:
            continue
    return date(year, month, 28)


def within_window(data: date, today: date, months: int) -> bool:
    return data >= window_start(today, months)


def is_edital_news(noticia: NoticiaMCTI) -> bool:
    """Chapéu, título ou linha fina citam edital, chamada ou chamamento (sem IA)."""
    return bool(_EDITAL_NEWS.search(_plain(noticia.resumo)))


# ---- links do edital ---------------------------------------------------------------------------


@dataclass
class LinkDeEdital:
    url: str
    titulo: str
    tipo: str
    download: str = ""
    executor: str = ""

    def as_anexo(self) -> Dict[str, str]:
        return {"titulo": self.titulo, "link": self.url, "tipo": "pdf" if self.tipo == KIND_DOCUMENT else "pagina"}


def executor_of(url: str) -> str:
    """`cnpq` ou `finep` quando o link está no site deles; vazio no resto."""
    parsed = urlparse(url)
    host = parsed.netloc.lower().split(":")[0]
    path = parsed.path.lower()
    if host.endswith("cnpq.br") or (host == "www.gov.br" and path.startswith("/cnpq")):
        return EXECUTOR_CNPQ
    if host == "finep.gov.br" or host.endswith(".finep.gov.br"):
        return EXECUTOR_FINEP
    return ""


def title_cites_executor(titulo: str) -> str:
    """`cnpq` ou `finep` quando o título cita a chamada como deles ("Chamada CNPq/MCTI…", "MCTI e CNPq abrem…")."""
    plain = _plain(titulo)
    if _CNPQ_TITLE.search(plain):
        return EXECUTOR_CNPQ
    if _FINEP_TITLE.search(plain):
        return EXECUTOR_FINEP
    return ""


def _drive_download(url: str) -> str:
    parsed = urlparse(url)
    if parsed.netloc.lower() != "drive.google.com":
        return ""
    match = _DRIVE_FILE.match(parsed.path)
    if match:
        return f"https://drive.google.com/uc?export=download&id={match.group(1)}"
    file_id = parse_qs(parsed.query).get("id", [""])[0]
    return f"https://drive.google.com/uc?export=download&id={file_id}" if file_id else ""


def _is_document(url: str) -> bool:
    path = urlparse(url).path.lower()
    return path.endswith(_DOCUMENT_EXTENSIONS) or "/@@display-file/" in path or ".pdf/" in path


def _is_ignored(url: str, page_url: str) -> bool:
    parsed = urlparse(url)
    host = parsed.netloc.lower()
    path = parsed.path.rstrip("/").lower()
    if parsed.scheme not in ("http", "https"):
        return True
    if any(part in host for part in _IGNORED_HOST_PARTS):
        return True
    if "sharepoint.com" in host and "/personal/" in path:
        return True
    if "resolveuid" in path or url.split("#")[0] == page_url.split("#")[0]:
        return True
    if "/noticias/" in path or path.endswith("/noticias"):
        return True
    # Página inicial de um órgão: sem caminho, ou só o idioma ("/pt-br", "/cnpq/pt-br").
    segments = [s for s in path.split("/") if s]
    return not segments or segments[-1] in ("pt-br", "en", "es") and len(segments) <= 2


def _content_root(soup: BeautifulSoup):
    root = soup.select_one("#content-core") or soup.select_one("#parent-fieldname-text") or soup.select_one("main")
    if root is None:
        return soup
    for element in root.find_all(["nav", "header", "footer", "script", "style"]):
        element.decompose()
    return root


def edital_links(html: str, page_url: str) -> List[LinkDeEdital]:
    """Links do edital no corpo da notícia: documentos primeiro, depois páginas de edital."""
    return _links_in(_content_root(BeautifulSoup(html or "", "html.parser")), page_url)


def _links_in(root, page_url: str) -> List[LinkDeEdital]:
    documents, pages, seen = [], [], set()
    for anchor in root.find_all("a", href=True):
        url = urljoin(page_url, anchor["href"].strip())
        if url in seen or _is_ignored(url, page_url):
            continue
        titulo = " ".join(anchor.get_text(" ", strip=True).split()) or url.rstrip("/").rsplit("/", 1)[-1]
        drive = _drive_download(url)
        if drive or _is_document(url):
            documents.append(LinkDeEdital(url, titulo, KIND_DOCUMENT, drive or url, executor_of(url)))
        elif _EDITAL_PAGE_WORDS.search(_plain(f"{titulo} {urlparse(url).path}")):
            pages.append(LinkDeEdital(url, titulo, KIND_PAGE, url, executor_of(url)))
        else:
            continue  # o mesmo endereço pode voltar com um texto que cite o edital
        seen.add(url)
    return documents + pages


def news_text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    return " ".join(_content_root(soup).get_text(" ", strip=True).split())


# ---- a fonte -----------------------------------------------------------------------------------


@dataclass
class MctiStats:
    janela: int = 0
    edital: int = 0
    cnpq: int = 0
    finep: int = 0
    sem_link: int = 0
    ja_lidos: int = 0
    lidos: int = 0
    acima_do_teto: int = 0
    falhas: int = 0

    def line(self) -> str:
        return (
            f"[mcti] janela: {self.janela} notícias; edital: {self.edital}; CNPq: {self.cnpq}; "
            f"Finep: {self.finep}; sem link: {self.sem_link}; já lidos: {self.ja_lidos}; "
            f"lidos agora: {self.lidos}; acima do teto: {self.acima_do_teto}; falhas: {self.falhas}"
        )


def _browser_session() -> requests.Session:
    """O gov.br/mcti responde 403 ao User-Agent padrão do requests (17/12/2026); o de navegador passa."""
    session = requests.Session()
    session.headers["User-Agent"] = page_reader.USER_AGENT
    return session


def _external_document(fetched: page_reader.FetchedLink) -> FetchedDocument:
    if fetched.content:
        return FetchedDocument(content=fetched.content)
    if fetched.html is None and fetched.text:
        return FetchedDocument(text=fetched.text)
    return FetchedDocument()


class MctiSource(ISource[RawEdital]):
    """Editais do MCTI a partir das notícias do ministério (spec 021)."""

    def __init__(
        self,
        processed_urls: Optional[Set[str]] = None,
        today: Optional[date] = None,
        fetcher: Optional[GovBrFetcher] = None,
        fetch_external: Optional[Callable[[str], page_reader.FetchedLink]] = None,
        pdf_to_text: Optional[Callable[[bytes], str]] = None,
        environ: Mapping[str, str] = os.environ,
        start_url: str = MCTI_NEWS_URL,
    ) -> None:
        self.processed_urls = set(processed_urls or ())
        self.today = today or datetime.now().date()
        self.fetcher = fetcher or GovBrFetcher(direct_session=_browser_session(), source_name=SOURCE_NAME)
        self.fetch_external = fetch_external or page_reader.fetch_link
        self.pdf_to_text = pdf_to_text or pdfplumber_text
        self.start_url = start_url
        self.window_months = _env_int(environ, WINDOW_ENV, DEFAULT_WINDOW_MONTHS)
        self.max_pages = _env_int(environ, MAX_PAGES_ENV, DEFAULT_MAX_PAGES)
        self.max_editais = _env_int(environ, MAX_EDITAIS_ENV, DEFAULT_MAX_EDITAIS)
        self.last_listing_count = 0
        self.rejections: Dict[str, str] = {}
        self.stats = MctiStats()

    # -- listagem --

    def _page_url(self, index: int) -> str:
        return self.start_url if index == 0 else f"{self.start_url}?b_start:int={index * PAGE_SIZE}"

    def recent_news(self) -> List[NoticiaMCTI]:
        """As notícias da janela, das mais novas para as mais antigas (para na primeira fora)."""
        noticias: List[NoticiaMCTI] = []
        for index in range(self.max_pages):
            html = self.fetcher.get_html(self._page_url(index), listing=index == 0)
            page = parse_listing(html, self.start_url)
            if index == 0:
                self.last_listing_count = len(page)
            if not page:
                break
            for noticia in page:
                if not within_window(noticia.data, self.today, self.window_months):
                    return noticias
                noticias.append(noticia)
        else:
            logger.warning("MCTI: teto de %s páginas da listagem atingido.", self.max_pages)
        return noticias

    # -- leitura de um edital --

    def _fetch_document(self, link: LinkDeEdital) -> FetchedDocument:
        if urlparse(link.download).netloc.lower() == "www.gov.br":
            try:
                return self.fetcher.get_document(link.download)
            except requests.RequestException as exc:
                logger.warning("MCTI: documento inacessível (%s): %s", type(exc).__name__, link.download)
                return FetchedDocument()
        try:
            return _external_document(self.fetch_external(link.download))
        except Exception as exc:
            logger.warning("MCTI: documento inacessível (%s): %s", type(exc).__name__, link.download)
            return FetchedDocument()

    def _fetch_page_link(self, url: str) -> page_reader.FetchedLink:
        """Para o `read_from_page`: páginas do gov.br vêm com HTML; documentos, em bytes ou texto."""
        if urlparse(url).netloc.lower() == "www.gov.br":
            if _is_document(url):
                document = self.fetcher.get_document(url)
                return page_reader.FetchedLink(content=document.content, text=document.text or "", final_url=url)
            return page_reader.FetchedLink(html=self.fetcher.get_html(url), final_url=url)
        return self.fetch_external(url)

    def _from_document(self, noticia, link, anexos, contexto) -> RawEdital:
        text, visual = document_reading(self._fetch_document(link), link.titulo, link.url, self.pdf_to_text, SOURCE_NAME)
        failure, combined, visuals = "", None, None
        if text is None:
            failure = READ_FAILURE_DOWNLOAD
        elif not text.strip() and not visual:
            failure = READ_FAILURE_NO_TEXT
        else:
            combined, _, visuals = combine_with_visual([(link.titulo, text, visual)], contexto)
        if failure:
            logger.warning("MCTI: %s: %s (notícia: %s)", failure, link.url, noticia.titulo)
        else:
            logger.info("MCTI: edital lido pelo documento: %s (notícia: %s)", link.url, noticia.titulo)
        return self._raw(noticia, link, anexos, contexto, combined, failure, "documento", visuals)

    def _from_page(self, noticia, link, contexto) -> RawEdital:
        try:
            fetched = self._fetch_page_link(link.url)
        except Exception as exc:
            logger.warning("MCTI: página do edital inacessível (%s): %s", type(exc).__name__, link.url)
            return self._raw(noticia, link, [], contexto, None, READ_FAILURE_DOWNLOAD, "página", None)
        if not fetched.is_page:
            # O link era um documento disfarçado de página: lê como documento.
            document = FetchedDocument(content=fetched.content, text=fetched.text if fetched.content is None else None)
            text, visual = document_reading(document, link.titulo, link.url, self.pdf_to_text, SOURCE_NAME)
            if text is None or (not text.strip() and not visual):
                return self._raw(noticia, link, [], contexto, None, READ_FAILURE_NO_TEXT, "documento", None)
            combined, _, visuals = combine_with_visual([(link.titulo, text, visual)], contexto)
            return self._raw(noticia, link, [], contexto, combined, "", "documento", visuals)
        reading = page_reader.read_from_page(fetched, self._fetch_page_link)
        if reading.reason == page_reader.REASON_LISTING:
            logger.info("MCTI: página com vários editais, tratada como lista: %s", link.url)
            return None
        text = f"{reading.text}\n\n{contexto}".strip() if reading.text else ""
        failure = "" if text else READ_FAILURE_NO_TEXT
        return self._raw(noticia, link, reading.anexos, contexto, text or None, failure, reading.origin,
                         reading.visual or None)

    def _raw(self, noticia, link, anexos, contexto, text, failure, origin, visual) -> RawEdital:
        descricao = " ".join(x for x in (noticia.linha_fina, contexto) if x)
        if len(descricao) > DESCRIPTION_MAX_CHARS:
            descricao = descricao[:DESCRIPTION_MAX_CHARS].rsplit(" ", 1)[0] + "…"
        return RawEdital(
            # O texto do link só vale como título quando é o nome do edital ("Edital nº 001/2026 – …");
            # "Acesse a chamada completa" e "Clique aqui" ficam com o título da notícia.
            title=link.titulo if _NUMBER_YEAR.search(link.titulo) else noticia.titulo,
            url=link.url,
            raw_agency=AGENCY,
            raw_description=descricao,
            pdf_text=text,
            raw_tags=["mcti"],
            # Declarado: o órgão lido no documento pode ser o parceiro (Embrapii, AEB).
            raw_fonte_key=FONTE_KEY,
            raw_anexos=anexos or None,
            read_failure=failure,
            document_origin=origin,
            # Spec 023: a página do parceiro sem o PDF é resumo, não o documento oficial.
            official_document=origin == "documento",
            visual_documents=visual,
        )

    # -- uma notícia --

    def _executor(self, noticia: NoticiaMCTI, links: List[LinkDeEdital]) -> str:
        for link in links:
            if link.executor:
                return link.executor
        return title_cites_executor(noticia.titulo)

    def _edital_documents(self, links: List[LinkDeEdital]) -> List[LinkDeEdital]:
        """Os originais de edital (as alterações e os documentos de apoio ficam de fora)."""
        documents = [l for l in links if l.tipo == KIND_DOCUMENT]
        if not documents:
            return [l for l in links if l.tipo == KIND_PAGE][:1]
        anexos = [l.as_anexo() for l in documents]
        editais = [a for a in anexos if classify_attachment(a["titulo"], a["link"]) == ROLE_EDITAL]
        if len(editais) > 1:
            chosen = {a["link"] for a in editais}
        else:
            original, _ = select_documents(anexos, newest_first=True)
            chosen = {original["link"]} if original else set()
        return [l for l in documents if l.url in chosen]

    def _read_news(self, noticia: NoticiaMCTI, budget: int) -> Tuple[List[RawEdital], int]:
        root = _content_root(BeautifulSoup(self.fetcher.get_html(noticia.url) or "", "html.parser"))
        links = _links_in(root, noticia.url)
        executor = self._executor(noticia, links)
        if executor:
            reason = REASON_EXECUTOR[executor]
            setattr(self.stats, executor, getattr(self.stats, executor) + 1)
            self.rejections[noticia.url] = reason
            logger.info("MCTI: pulada (%s): %s", reason, noticia.titulo)
            return [], 0
        if not links:
            self.stats.sem_link += 1
            logger.info("MCTI: sem link do edital: %s", noticia.titulo)
            return [], 0
        editais = self._edital_documents(links)
        if not editais:
            self.stats.sem_link += 1
            logger.info("MCTI: sem documento de edital (só apoio): %s", noticia.titulo)
            return [], 0
        if len(editais) > page_reader.MAX_EDITAIS_IN_PAGE:
            self.stats.sem_link += 1
            logger.info("MCTI: notícia com %s editais, tratada como lista: %s", len(editais), noticia.titulo)
            return [], 0
        contexto = " ".join(root.get_text(" ", strip=True).split())
        anexos = [l.as_anexo() for l in links if l.tipo == KIND_DOCUMENT]
        results: List[RawEdital] = []
        read = 0
        for link in editais:
            if link.url in self.processed_urls:
                self.stats.ja_lidos += 1
                continue
            if read >= budget:
                self.stats.acima_do_teto += 1
                continue
            raw = self._from_document(noticia, link, anexos, contexto) if link.tipo == KIND_DOCUMENT \
                else self._from_page(noticia, link, contexto)
            read += 1
            if raw is not None:
                results.append(raw)
        return results, read

    def read(self) -> List[RawEdital]:
        try:
            noticias = self.recent_news()
        except requests.RequestException as exc:
            logger.error("rede: listagem do MCTI indisponível (%s): %s", type(exc).__name__, exc)
            self.last_listing_count = 0
            return []
        self.stats.janela = len(noticias)
        results: List[RawEdital] = []
        for noticia in noticias:
            if not is_edital_news(noticia):
                continue
            self.stats.edital += 1
            if noticia.url in self.processed_urls:
                logger.info("MCTI: notícia já recusada antes (índice de recusados): %s", noticia.titulo)
                continue
            try:
                found, read = self._read_news(noticia, self.max_editais - self.stats.lidos)
            except Exception as exc:
                self.stats.falhas += 1
                logger.error("MCTI: notícia não lida (%s): %s: %s", type(exc).__name__, noticia.url, exc)
                continue
            self.stats.lidos += read
            results.extend(found)
        logger.info(self.stats.line())
        return results
