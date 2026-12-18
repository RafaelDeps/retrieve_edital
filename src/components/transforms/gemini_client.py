"""
Provedor Gemini (padrão) para a extração por IA, no nível gratuito.

- O texto do PDF é extraído localmente e só o texto é enviado. Exceção (spec 013): o
  documento sem texto (escaneado) vai inteiro na chamada, ou só o link, que a IA
  busca ela mesma; até `LEITURA_VISUAL_MAX_POR_EXECUCAO` documentos por processo.
- As chamadas respeitam um intervalo mínimo, compartilhado pelas threads.
- 429 por minuto: espera o tempo indicado pelo Google e tenta de novo, com teto.
- Cota diária esgotada, limite por minuto persistente ou chave inválida: a IA fica
  indisponível no resto da execução e `AIUnavailableError` sobe para quem chamou,
  que adia o item (constituição 1.1.0, Princípio V).

A chave nunca entra em mensagem de log nem de exceção.
"""

import json
import logging
import os
import re
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

from google import genai
from google.genai import errors, types

from src.core.interfaces import IExtractionService
from src.components.transforms import extraction_prompts, visual_reading
from src.components.transforms.visual_reading import VisualDocument
from src.components.transforms.extraction_prompts import (
    SYSTEM_CLASSIFY,
    SYSTEM_EXTRACTION,
    SYSTEM_FINEP,
    build_classify_titles_prompt,
    build_extraction_prompt,
    build_finep_prompt,
    heuristic_title_classification,
    map_to_domain,
    normalize_finep_category,
    OffTopicError,
    SupportingDocumentError,
    document_kind,
    DOCUMENT_KIND_SUPPORT,
    theme_verdict,
)
from src.components.transforms.extraction_service import GEMINI_KEY_ENV, AIUnavailableError

logger = logging.getLogger(__name__)

DEFAULT_GEMINI_MODEL = "gemini-3.5-flash-lite"
# 5 s = 12 chamadas por minuto, com folga abaixo das 15 do nível gratuito do
# Flash-Lite. Com 4 s o ritmo ficava no próprio limite, e retentativas somadas
# geravam 429 por minuto (visto na coleta completa de 25/11/2026).
DEFAULT_MIN_INTERVAL_SEC = 5.0
DEFAULT_MAX_RETRIES = 5
DEFAULT_MAX_TOTAL_WAIT_SEC = 300.0
DEFAULT_TIMEOUT_SEC = 120.0
DEFAULT_RETRY_DELAY_SEC = 10.0

REASON_DAILY_QUOTA = "cota diária esgotada"
REASON_PERSISTENT_RATE_LIMIT = "limite por minuto persistente (tratado como cota diária)"
REASON_INVALID_KEY = "chave do Gemini inválida"

ERROR_DAILY = "daily"
ERROR_PER_MINUTE = "per_minute"
ERROR_AUTH = "auth"
ERROR_TRANSIENT = "transient"
ERROR_ITEM = "item"

DAILY_QUOTA_MARKER = "perday"
AUTH_REASONS = ("API_KEY_INVALID", "PERMISSION_DENIED", "UNAUTHENTICATED")
TRANSIENT_STATUS_CODES = (500, 502, 503, 504)
# Exceções de rede do transporte HTTP do SDK (httpx e afins), reconhecidas pelo
# nome para não depender de qual biblioteca o SDK usa por baixo.
NETWORK_ERROR_SUFFIXES = ("TimeoutException", "TransportError", "NetworkError", "ConnectError")
PDF_MIME_TYPE = "application/pdf"
URL_RETRIEVAL_SUCCESS = "URL_RETRIEVAL_STATUS_SUCCESS"
_DURATION_PATTERN = re.compile(r"^\s*([\d.]+)\s*s\s*$")


def _env_number(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        logger.warning("%s inválido (%r); usando o padrão %s.", name, raw, default)
        return default
    if value < 0:
        logger.warning("%s negativo (%r); usando o padrão %s.", name, raw, default)
        return default
    return value


def _error_details(exc: Exception) -> List[Dict[str, Any]]:
    """Os itens de `error.details` do JSON de erro do Google, quando existem."""
    payload = getattr(exc, "details", None)
    if isinstance(payload, list) and payload:
        payload = payload[0]
    if not isinstance(payload, dict):
        return []
    error = payload.get("error", payload)
    details = error.get("details") if isinstance(error, dict) else None
    return [d for d in details if isinstance(d, dict)] if isinstance(details, list) else []


def _quota_ids(details: Iterable[Dict[str, Any]]) -> List[str]:
    ids = []
    for detail in details:
        for violation in detail.get("violations") or []:
            if isinstance(violation, dict) and violation.get("quotaId"):
                ids.append(str(violation["quotaId"]))
    return ids


def _is_network_error(exc: Exception) -> bool:
    """Timeout ou falha de conexão, venha do Python ou do transporte HTTP do SDK."""
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return True
    return any(
        name.endswith(NETWORK_ERROR_SUFFIXES) for name in (c.__name__ for c in type(exc).__mro__)
    )


def classify_api_error(exc: Exception) -> str:
    """Separa o erro em cota diária, limite por minuto, chave, transitório ou erro do item."""
    if _is_network_error(exc):
        return ERROR_TRANSIENT
    code = getattr(exc, "code", None)
    if not isinstance(exc, errors.APIError) or code is None:
        return ERROR_ITEM
    details = _error_details(exc)
    if code == 429:
        if any(DAILY_QUOTA_MARKER in quota.lower() for quota in _quota_ids(details)):
            return ERROR_DAILY
        return ERROR_PER_MINUTE
    reasons = {str(d.get("reason", "")) for d in details}
    status = str(getattr(exc, "status", "") or "")
    if code in (401, 403) or reasons & set(AUTH_REASONS) or status in AUTH_REASONS:
        return ERROR_AUTH
    if code in TRANSIENT_STATUS_CODES:
        return ERROR_TRANSIENT
    return ERROR_ITEM


def retry_delay_seconds(exc: Exception, default: float = DEFAULT_RETRY_DELAY_SEC) -> float:
    """Lê `RetryInfo.retryDelay` ("37s"); sem ele, o padrão."""
    for detail in _error_details(exc):
        delay = detail.get("retryDelay")
        if isinstance(delay, str):
            match = _DURATION_PATTERN.match(delay)
            if match:
                return float(match.group(1))
    return default


def _describe(exc: Exception) -> str:
    """Resumo do erro sem o corpo da resposta nem cabeçalhos (onde nada sensível deve vazar)."""
    code = getattr(exc, "code", None)
    status = getattr(exc, "status", None)
    if code is not None:
        return f"{code} {status or ''}".strip()
    return type(exc).__name__


class RateLimiter:
    """Garante um intervalo mínimo entre chamadas, valendo para todas as threads."""

    def __init__(self, min_interval: float, clock: Callable[[], float], sleep: Callable[[float], None]):
        self.min_interval = min_interval
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._last_call: Optional[float] = None

    def wait(self) -> None:
        with self._lock:
            if self._last_call is not None:
                remaining = self.min_interval - (self._clock() - self._last_call)
                if remaining > 0:
                    self._sleep(remaining)
            self._last_call = self._clock()


class GeminiExtractionService(IExtractionService):
    """Extração por IA com o Gemini (texto local → JSON do edital)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        client: Any = None,
        model: Optional[str] = None,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.model = model or os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL
        self.max_retries = int(_env_number("GEMINI_MAX_RETRIES", DEFAULT_MAX_RETRIES))
        self.max_total_wait = _env_number("GEMINI_MAX_TOTAL_WAIT_SEC", DEFAULT_MAX_TOTAL_WAIT_SEC)
        timeout_sec = _env_number("GEMINI_TIMEOUT_SEC", DEFAULT_TIMEOUT_SEC)
        if client is None:
            key = (api_key or os.getenv(GEMINI_KEY_ENV) or "").strip()
            if not key:
                raise ValueError(f"{GEMINI_KEY_ENV} ausente.")
            client = genai.Client(
                api_key=key, http_options=types.HttpOptions(timeout=int(timeout_sec * 1000))
            )
        self.client = client
        self._sleep = sleep
        self._limiter = RateLimiter(
            _env_number("GEMINI_MIN_INTERVAL_SEC", DEFAULT_MIN_INTERVAL_SEC), clock, sleep
        )
        self._state_lock = threading.Lock()
        self._unavailable_reason: Optional[str] = None
        # Documentos lidos como imagem neste processo (spec 013), para o teto e o [flow-stats].
        self.visual_reads = 0

    # ---- estado ----------------------------------------------------------

    @property
    def unavailable_reason(self) -> Optional[str]:
        return self._unavailable_reason

    def _mark_unavailable(self, reason: str) -> AIUnavailableError:
        with self._state_lock:
            first_time = self._unavailable_reason is None
            if first_time:
                self._unavailable_reason = reason
            reason = self._unavailable_reason
        if first_time:
            logger.error(
                "IA indisponível no resto desta execução: %s. Os itens restantes serão adiados.",
                reason,
            )
        return AIUnavailableError(reason)

    # ---- chamada com limites ----------------------------------------------

    def _generate(self, system: str, prompt: str, context: str) -> str:
        return self._generate_response(system, prompt, context).text or ""

    def _generate_response(self, system: str, contents: Any, context: str, tools: Optional[list] = None):
        """A chamada com ritmo, retentativas e cota. `contents`: texto ou lista de partes."""
        waited = 0.0
        attempt = 0
        while True:
            if self._unavailable_reason is not None:
                raise AIUnavailableError(self._unavailable_reason)
            self._limiter.wait()
            try:
                config = types.GenerateContentConfig(
                    system_instruction=system,
                    response_mime_type="application/json",
                    temperature=0,
                    tools=tools,
                )
                return self.client.models.generate_content(
                    model=self.model, contents=contents, config=config
                )
            except Exception as exc:
                kind = classify_api_error(exc)
                if kind == ERROR_DAILY:
                    raise self._mark_unavailable(REASON_DAILY_QUOTA) from None
                if kind == ERROR_AUTH:
                    raise self._mark_unavailable(REASON_INVALID_KEY) from None
                if kind not in (ERROR_PER_MINUTE, ERROR_TRANSIENT):
                    raise
                remaining = self.max_total_wait - waited
                if attempt >= self.max_retries or remaining <= 0:
                    if kind == ERROR_PER_MINUTE:
                        raise self._mark_unavailable(REASON_PERSISTENT_RATE_LIMIT) from None
                    logger.error(
                        "Gemini indisponível temporariamente (%s) após %s tentativas: %s",
                        _describe(exc), attempt + 1, context,
                    )
                    raise
                delay = min(retry_delay_seconds(exc), remaining)
                attempt += 1
                logger.warning(
                    "Gemini %s em %s; nova tentativa %s/%s em %.0fs.",
                    _describe(exc), context, attempt, self.max_retries, delay,
                )
                self._sleep(delay)
                waited += delay

    # ---- usos --------------------------------------------------------------

    def extract_from_pdf(self, pdf_bytes: bytes, filename: str, check_theme: bool = False):
        text = extraction_prompts.extract_text_with_pdfplumber(pdf_bytes)
        doc = visual_reading.candidate(filename, "", text, pdf_bytes, visual_reading.pdf_pages(pdf_bytes))
        visual = [doc] if doc else None
        return self.extract_from_text(text, filename, check_theme=check_theme, visual_documents=visual)

    # ---- leitura visual (spec 013) ----------------------------------------

    def _accepted_visual(self, docs: Optional[List[VisualDocument]], filename: str) -> List[VisualDocument]:
        """Os documentos dentro dos tetos de páginas, de tamanho e do processo, já contados."""
        if not docs:
            return []
        accepted = []
        for doc in docs or []:
            ok, why = visual_reading.within_limits(doc.content, doc.paginas)
            if not ok:
                logger.warning("Leitura visual recusada (%s): %s", why, doc.titulo or filename)
                continue
            accepted.append(doc)
        with self._state_lock:
            room = max(visual_reading.max_per_run() - self.visual_reads, 0)
            if len(accepted) > room:
                for doc in accepted[room:]:
                    logger.warning(
                        "Teto de leitura visual por execução atingido; fica para a próxima: %s",
                        doc.titulo or filename,
                    )
                accepted = accepted[:room]
            self.visual_reads += len(accepted)
        for doc in accepted:
            logger.info(
                "Leitura visual: %s (%s, %s)", doc.titulo or filename, doc.motivo, visual_reading.via(doc)
            )
        return accepted

    @staticmethod
    def _visual_contents(text: str, check_theme: bool, docs: List[VisualDocument]):
        """Texto + PDFs anexados; os sem arquivo vão como link, com a ferramenta de busca."""
        urls = [doc.url for doc in docs if not doc.content]
        parts: List[Any] = [build_extraction_prompt(text, check_theme, visual_urls=urls)]
        parts += [types.Part.from_bytes(data=doc.content, mime_type=PDF_MIME_TYPE) for doc in docs if doc.content]
        tools = [types.Tool(url_context=types.UrlContext())] if urls else None
        return parts, tools

    @staticmethod
    def _failed_urls(response: Any) -> List[str]:
        """URLs que a IA não conseguiu buscar (sem `URL_RETRIEVAL_STATUS_SUCCESS`)."""
        failed = []
        for candidate in getattr(response, "candidates", None) or []:
            metadata = getattr(candidate, "url_context_metadata", None)
            for item in getattr(metadata, "url_metadata", None) or []:
                status = str(getattr(item, "url_retrieval_status", "") or "")
                if not status.endswith(URL_RETRIEVAL_SUCCESS):
                    failed.append(str(getattr(item, "retrieved_url", "") or ""))
        return failed

    def extract_from_text(
        self,
        text: str,
        filename: str,
        check_theme: bool = False,
        visual_documents: Optional[List[VisualDocument]] = None,
    ):
        visual = self._accepted_visual(visual_documents, filename)
        if not (text or "").strip() and not visual:
            logger.warning("Falha de extração: PDF sem texto (%s); IA não chamada.", filename)
            return None
        try:
            text_for_ai = text or extraction_prompts.VISUAL_EMPTY_TEXT
            if visual:
                contents, tools = self._visual_contents(text_for_ai, check_theme, visual)
                try:
                    response = self._generate_response(
                        SYSTEM_EXTRACTION, contents, f"extract {filename}", tools=tools
                    )
                except Exception:
                    with self._state_lock:  # não lidos: a vaga volta para o teto
                        self.visual_reads -= len(visual)
                    raise
                failed = self._failed_urls(response) if tools else []
                if tools and (failed or not self._failed_urls_known(response)):
                    logger.error(
                        "Leitura visual: a IA não buscou o documento pelo link (%s): %s",
                        ", ".join(u for u in failed if u) or "sem confirmação da busca", filename,
                    )
                    return None
                raw = response.text or ""
            else:
                raw = self._generate(
                    SYSTEM_EXTRACTION, build_extraction_prompt(text_for_ai, check_theme), f"extract {filename}"
                )
            data = json.loads(raw)
            if check_theme:
                is_funding, motivo = theme_verdict(data)
                if not is_funding:
                    raise OffTopicError(motivo or "não é oportunidade de fomento")
            if document_kind(data) == DOCUMENT_KIND_SUPPORT:
                raise SupportingDocumentError(domain=map_to_domain(data, text))
            return map_to_domain(data, text)
        except (AIUnavailableError, OffTopicError, SupportingDocumentError):
            raise
        except json.JSONDecodeError:
            logger.error("Falha de extração: resposta do Gemini não é JSON (%s).", filename)
            return None
        except Exception as exc:
            logger.error("Falha de extração com o Gemini (%s): %s", filename, _describe(exc))
            return None

    @staticmethod
    def _failed_urls_known(response: Any) -> bool:
        """A resposta trouxe o relatório da busca por link."""
        return any(
            getattr(getattr(c, "url_context_metadata", None), "url_metadata", None)
            for c in getattr(response, "candidates", None) or []
        )

    def classify_document_titles(self, titles: List[str]) -> Dict[str, str]:
        if not titles:
            return {}
        try:
            raw = self._generate(
                SYSTEM_CLASSIFY, build_classify_titles_prompt(titles), "classify_document_titles"
            )
            classification = json.loads(raw)
            if not isinstance(classification, dict):
                raise ValueError("classificação não é um objeto JSON")
            logger.info("Classified %s titles: %s", len(titles), classification)
            return classification
        except Exception as exc:
            logger.warning(
                "Classificação de títulos pelo Gemini falhou (%s); usando a heurística.",
                getattr(exc, "reason", None) or _describe(exc),
            )
            return heuristic_title_classification(titles)

    def read_eligibility(self, text: str, filename: str, finep: bool = False):
        if not (text or "").strip():
            return {}
        try:
            raw = self._generate(
                extraction_prompts.SYSTEM_ELIGIBILITY,
                extraction_prompts.build_eligibility_prompt(text, finep),
                f"eligibility {filename}",
            )
            return extraction_prompts.parse_eligibility_response(json.loads(raw or "{}"), finep)
        except AIUnavailableError:
            raise
        except Exception as exc:
            logger.warning("Leitura curta de elegibilidade falhou (%s): %s", filename, _describe(exc))
            return {}

    def confirm_listing_page(self, url: str, title: str, link_texts: List[str]) -> Dict[str, Any]:
        """Página é lista de editais? (spec 015). `AIUnavailableError` sobe; o resto vira "não"."""
        try:
            raw = self._generate(
                extraction_prompts.SYSTEM_LISTING,
                extraction_prompts.build_listing_prompt(url, title, link_texts),
                f"confirm_listing_page {url}",
            )
            data = json.loads(raw or "{}")
        except AIUnavailableError:
            raise
        except Exception as exc:
            logger.warning("Confirmação de página de editais falhou (%s): %s", url, _describe(exc))
            data = None
        return extraction_prompts.parse_listing_response(data)

    def generate_text(self, prompt: str, system: str = "") -> str:
        """Texto livre para a geração de scrapers (spec 022); `AIUnavailableError` sobe, o resto também."""
        return self._generate(system, prompt, "generate_text")

    def categorize_finep_by_description(self, description: str) -> str:
        if not (description or "").strip():
            return extraction_prompts.FINEP_DEFAULT_CATEGORY
        try:
            raw = self._generate(SYSTEM_FINEP, build_finep_prompt(description), "categorize_finep")
            data = json.loads(raw or "{}")
            return normalize_finep_category(data.get("categoria") if isinstance(data, dict) else "")
        except Exception as exc:
            logger.warning(
                "Categorização FINEP pelo Gemini falhou (%s).",
                getattr(exc, "reason", None) or _describe(exc),
            )
            return ""
