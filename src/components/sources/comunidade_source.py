"""
Indicações de editais pela comunidade (spec 009).

O portal tem um formulário público ("Contribua") que abre uma issue em
RafaelDeps/portal_edital com título "[Indicação] …" e seções fixas (link oficial,
órgão, prazo, observações). Esta fonte lê essas issues e devolve, como
`RawEdital`, só as que valem a leitura pela IA:

- link inválido, já resolvido, já no acervo ou além do teto: não segue;
- link que não abre: recusa de validade curta;
- título ou texto com termo claro de outro assunto (concurso público, licitação…):
  recusa sem IA (`theme_filter`).

O que segue carrega `community` (os campos do formulário, só como reserva) e
`raw_fonte_key="comunidade"`. A verificação de tema pela IA e as regras de
publicação ficam no Transform; a resposta na issue, no fluxo.
"""

import json
import logging
import os
import re
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional, Set, Tuple, Union
from urllib.parse import urlparse

import requests

from src.core.interfaces import ISource
from src.domain.models import RawEdital
from src.components.sources.github_issues import IndicacoesClient
from src.components.sources.edital_page_reader import (
    ORIGIN_DOCUMENT,
    FetchedLink,
    as_fetched_link,
    fetch_link,
    read_from_page,
)
from src.components.transforms.theme_filter import off_topic_term
from src.processed_store import DEFAULT_PATH as PROCESSED_PATH

logger = logging.getLogger(__name__)

FONTE_KEY = "comunidade"
SUGGESTION_LABEL = "indicacao-edital"
SUGGESTION_TITLE_PREFIX = "[Indicação]"
COMMUNITY_TAG = "indicação da comunidade"
MAX_PER_RUN_ENV = "COMUNIDADE_MAX_POR_EXECUCAO"
DEFAULT_MAX_PER_RUN = 10
NO_RESPONSE = "_No response_"
OUTPUT_DIRS = (Path("data/output"), Path("data/arquivo"))

FIELD_HEADINGS = {
    "link oficial do edital": "link",
    "órgão de fomento / instituição": "orgao",
    "prazo de encerramento": "prazo",
    "observações": "observacoes",
    # Campo opcional do formulário (spec 015, ponto de contato com o portal): a
    # página onde a instituição publica os editais. O rótulo não pode mudar sem
    # avisar o coletor.
    "página de editais da instituição": "pagina_editais",
}
# O portal passou a marcar campos com "(opcional)" no rótulo ("Prazo de
# encerramento (opcional)"); o sufixo é ignorado na leitura.
OPTIONAL_SUFFIX = re.compile(r"\s*\(opcional\)\s*$", re.IGNORECASE)

RESULT_ALREADY = "ja_no_portal"
RESULT_REFUSED = "recusado"

REASON_INVALID_LINK = "link inválido"
REASON_UNREACHABLE = "link inacessível"


def parse_sections(body: str, headings: Dict[str, str]) -> Dict[str, str]:
    """
    Campos de um formulário de issue do portal a partir das seções `### …` do
    corpo. `headings`: rótulo em minúsculas (sem "(opcional)") -> nome do campo.
    Usado pelas indicações de edital (spec 009) e de fonte (spec 018).
    """
    fields = {name: "" for name in headings.values()}
    current = None
    lines: Dict[str, List[str]] = {}
    for line in (body or "").splitlines():
        heading = re.match(r"^###\s+(.+?)\s*$", line)
        if heading:
            label = OPTIONAL_SUFFIX.sub("", heading.group(1).strip().lower())
            current = headings.get(label)
            if current:
                lines[current] = []
            continue
        if current:
            lines[current].append(line)
    for name, content in lines.items():
        value = "\n".join(content).strip()
        fields[name] = "" if value == NO_RESPONSE else value
    return fields


def parse_indicacao(body: str) -> Dict[str, str]:
    """Campos do formulário a partir das seções `### …` do corpo da issue."""
    return parse_sections(body, FIELD_HEADINGS)


def is_indicacao(issue: dict) -> bool:
    labels = {(label.get("name") or "") for label in issue.get("labels") or []}
    title = (issue.get("title") or "").strip()
    return SUGGESTION_LABEL in labels or title.startswith(SUGGESTION_TITLE_PREFIX)


def is_valid_url(value: str) -> bool:
    parsed = urlparse((value or "").strip())
    return parsed.scheme in ("http", "https") and bool(parsed.netloc) and " " not in value.strip()


def max_per_run() -> int:
    raw = os.getenv(MAX_PER_RUN_ENV)
    try:
        value = int(raw) if raw and raw.strip() else DEFAULT_MAX_PER_RUN
    except ValueError:
        value = DEFAULT_MAX_PER_RUN
    return value if value > 0 else DEFAULT_MAX_PER_RUN


def load_known_links(
    output_dirs: Iterable[Path] = OUTPUT_DIRS, processed_path: str = PROCESSED_PATH
) -> Set[str]:
    """Links do acervo: JSONs publicados e arquivados e todos os índices de processados."""
    links: Set[str] = set()
    for folder in output_dirs:
        for path in Path(folder).glob("*.json") if Path(folder).is_dir() else []:
            try:
                link = (json.loads(path.read_text(encoding="utf-8")).get("link") or "").strip()
            except (OSError, ValueError, AttributeError):
                continue
            if link:
                links.add(link)
    try:
        data = json.loads(Path(processed_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    for source, keys in (data or {}).items():
        if isinstance(keys, list):
            links.update(str(k).strip() for k in keys if k)
    return links


def default_fetch(url: str, govbr_fetcher=None) -> Tuple[Optional[bytes], Optional[str], str]:
    """
    Formato antigo de `fetch_link` (spec 016): `(bytes do PDF, texto da página,
    título)`. Sem o HTML, o link é lido sem os anexos da página.
    """
    fetched = fetch_link(url, govbr_fetcher)
    return fetched.content, (None if fetched.content else fetched.text), fetched.title


Fetch = Callable[[str], Union[FetchedLink, Tuple[Optional[bytes], Optional[str], str]]]


def build_raw_from_link(
    link: str,
    fetch: Fetch,
    orgao: str,
    issue,
    prazo: str = "",
    community_source: Optional[Dict[str, str]] = None,
    fetch_document: Optional[Callable[[str], FetchedLink]] = None,
    link_title: str = "",
) -> Tuple[Optional[RawEdital], Optional[str], bool]:
    """
    Baixa o link e monta o `RawEdital` de um edital indicado pela comunidade.

    Devolve `(raw, motivo_da_recusa, recusa_curta)`: link que não abre é recusa
    curta (pode voltar logo); termo claro de outro assunto é recusa sem IA. Usado
    pela indicação avulsa (spec 009) e pela leitura diária das fontes da
    comunidade (spec 015), que passa `community_source`.

    Spec 016: quando o link é a página do edital, o edital é lido pelo PDF
    principal da página, com as alterações, e os documentos da página vão para
    `raw_anexos` (`edital_page_reader.read_from_page`). `fetch_document` baixa
    esses documentos (padrão: o próprio `fetch`).

    Spec 017: um documento que altera outro edital (retificação, errata,
    prorrogação…) sai marcado com `document_type="alteração"` e `amends`
    (número/ano do edital citado), pelo texto do link (`link_title`), pelo
    título, pelo nome do arquivo ou pelo começo do texto. A checagem contra o
    acervo junta a alteração ao original em vez de publicar um card.
    """
    try:
        fetched = as_fetched_link(fetch(link), link)
    except Exception as exc:
        logger.warning("Link inacessível (%s): %s", type(exc).__name__, link)
        return None, REASON_UNREACHABLE, True

    reading = None
    if fetched.is_page:
        download = fetch_document or (lambda url: as_fetched_link(fetch(url), url))
        reading = read_from_page(fetched, download)

    sample = fetched.text or ""
    if fetched.content and not sample:
        from src.components.transforms.extraction_prompts import extract_text_with_pdfplumber

        try:
            sample = extract_text_with_pdfplumber(fetched.content)
        except Exception:
            sample = ""
    if reading is not None and reading.document_text:
        sample = f"{sample} {reading.document_text}"
    term = off_topic_term(fetched.title, sample)
    if term:
        return None, f"fora do tema: {term}", False

    amends = _amendment_of(link_title or fetched.title, link, fetched.title,
                           (reading.document_text if reading is not None and reading.document_text else sample), orgao)
    if amends:
        logger.info("Alteração do edital %s/%s: %s", amends["numero"], amends["ano"], link)

    if reading is not None:
        text = reading.text
        extra = {
            "raw_anexos": reading.anexos or None,
            "visual_documents": reading.visual or None,
            "document_origin": reading.origin,
        }
    else:
        text = None if fetched.content else (fetched.text or "")
        extra = {}
    # Spec 023: uma página sem o PDF do edital é notícia ou resumo; só o PDF (direto ou achado na página)
    # é o documento oficial que prova fluxo contínuo pela falta de prazo.
    official = not fetched.is_page or (reading is not None and reading.origin == ORIGIN_DOCUMENT)
    return (
        RawEdital(
            title=fetched.title or orgao or link,
            url=link,
            raw_agency=None,
            raw_description=None,
            pdf_content=fetched.content,
            pdf_text=text,
            document_type="alteração" if amends else "edital",
            official_document=official,
            amends=amends,
            raw_tags=[COMMUNITY_TAG],
            community={"orgao": orgao or "", "prazo": prazo or "", "issue": str(issue)},
            raw_fonte_key=FONTE_KEY,
            community_source=dict(community_source) if community_source else None,
            **extra,
        ),
        None,
        False,
    )


def _amendment_of(link_title: str, link: str, page_title: str, text: str, orgao: str) -> Optional[Dict]:
    from src.components.transforms.edital_identity import amendment_target

    target = amendment_target(link_title or "", link, page_title or "", text or "", orgao or "")
    if target is None:
        return None
    return {"numero": target.numero, "ano": target.ano}


class ComunidadeSource(ISource[RawEdital]):
    """Lê as indicações abertas do portal e devolve as que vão para a IA."""

    def __init__(
        self,
        client: Optional[IndicacoesClient] = None,
        fetch: Optional[Fetch] = None,
        known_links: Optional[Callable[[], Set[str]]] = None,
        resolved_links: Optional[Set[str]] = None,
        resolved_reasons: Optional[Dict[str, str]] = None,
        max_per_run_value: Optional[int] = None,
        govbr_fetcher=None,
        pending_links: Optional[Set[str]] = None,
    ) -> None:
        self.client = client or IndicacoesClient()
        # Alterações pendentes (spec 017): a indicação já foi respondida e fica
        # aberta até o edital original chegar; não é relida nem respondida de novo.
        self.pending_links = set(pending_links or ())
        if fetch is None:
            if govbr_fetcher is None:
                from src.components.sources.govbr_fetcher import GovBrFetcher

                govbr_fetcher = GovBrFetcher(source_name="Comunidade")
            self.fetcher = govbr_fetcher
            fetch = lambda url: fetch_link(url, govbr_fetcher)  # noqa: E731
        self.fetch = fetch
        self.known_links = known_links or load_known_links
        self.resolved_links = set(resolved_links or ())
        # Motivo das recusas já registradas. Uma indicação ainda ABERTA cujo link
        # já foi resolvido não foi respondida (ex.: recusada antes de existir o
        # PORTAL_ISSUES_TOKEN, 26/11/2026): responde com o resultado guardado,
        # sem reler o link nem gastar IA.
        self.resolved_reasons = dict(resolved_reasons or {})
        self.max_per_run = max_per_run_value or max_per_run()
        self.last_listing_count = 0
        self.rejections: Dict[str, str] = {}
        self.rejections_short: Dict[str, str] = {}
        self.results: Dict[str, Tuple[str, str]] = {}
        self.issues_by_link: Dict[str, int] = {}
        # Campos do formulário de cada link lido nesta execução: a promoção a
        # fonte da comunidade (spec 015) usa a página de editais informada.
        self.fields_by_link: Dict[str, Dict[str, str]] = {}
        self.invalid_issues: List[int] = []

    def read(self) -> List[RawEdital]:
        try:
            issues = [issue for issue in self.client.list_open() if is_indicacao(issue)]
        except requests.RequestException as exc:
            logger.error("Erro ao ler as indicações do portal: %s", exc)
            self.last_listing_count = 0
            return []
        self.last_listing_count = len(issues)
        logger.info("Indicações abertas no portal: %s.", len(issues))

        known = self.known_links()
        raw_items: List[RawEdital] = []
        to_read = 0
        for issue in issues:
            number = issue.get("number")
            fields = parse_indicacao(issue.get("body") or "")
            link = fields["link"].strip()
            if not is_valid_url(link):
                logger.info("Indicação #%s sem link válido.", number)
                self.invalid_issues.append(number)
                continue
            if link in self.issues_by_link:
                continue  # o mesmo link em outra indicação desta execução
            if link in self.pending_links:
                continue  # alteração pendente: a resposta vem quando ela for juntada
            if link in self.resolved_links:
                self.issues_by_link[link] = number
                if link in self.resolved_reasons:
                    self.results[link] = (RESULT_REFUSED, self.resolved_reasons[link])
                else:
                    self.results[link] = (RESULT_ALREADY, "")
                continue
            self.issues_by_link[link] = number
            if link in known:
                self.results[link] = (RESULT_ALREADY, "")
                continue
            if to_read >= self.max_per_run:
                del self.issues_by_link[link]  # fica para a próxima execução
                continue
            to_read += 1
            self.fields_by_link[link] = fields
            raw = self._read_one(link, fields, number)
            if raw is not None:
                raw_items.append(raw)
        logger.info("Indicações enviadas para leitura: %s.", len(raw_items))
        return raw_items

    def _read_one(self, link: str, fields: Dict[str, str], number: int) -> Optional[RawEdital]:
        raw, reason, short = build_raw_from_link(
            link, self.fetch, fields.get("orgao", ""), number, prazo=fields.get("prazo", "")
        )
        if raw is not None:
            return raw
        logger.info("Indicação #%s recusada sem IA (%s).", number, reason)
        if short:
            self.rejections_short[link] = reason
        else:
            self.rejections[link] = reason
        self.results[link] = (RESULT_REFUSED, reason)
        return None
