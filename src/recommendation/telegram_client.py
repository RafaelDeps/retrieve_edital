"""
Envio ao grupo do Telegram (spec 012 / feature 001).

Sem `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`, nada é enviado (modo prévia). O
token nunca aparece no log: os erros mostram só o código HTTP e a descrição da API.

Controle de taxa para grupos do Telegram (~20 msgs/min):
- aplica espaçamento mínimo entre envios consecutivos (`MIN_SEND_INTERVAL_SEC`);
- em `HTTP 429 Too Many Requests`, respeita `parameters.retry_after` (+1s de folga)
  com até `MAX_429_RETRIES` retentativas antes de falhar.
"""

import logging
import os
import re
import time
from typing import Any, Dict, Optional

import requests

logger = logging.getLogger(__name__)

TOKEN_ENV = "TELEGRAM_BOT_TOKEN"
CHAT_ENV = "TELEGRAM_CHAT_ID"
API_URL = "https://api.telegram.org/bot{token}/sendMessage"
TIMEOUT_SEC = 20
ATTEMPTS = 2
MAX_429_RETRIES = 4
RETRY_WAIT_SEC = 3
MIN_SEND_INTERVAL_SEC = 3.2
MAX_RETRY_AFTER_SEC = 120

_RETRY_AFTER_RE = re.compile(r"retry after\s+(\d+)", re.IGNORECASE)


class TelegramError(Exception):
    """O Telegram recusou ou não respondeu."""


def _extract_retry_after(body: Dict[str, Any], description: str) -> float:
    params = body.get("parameters") if isinstance(body, dict) else None
    raw = params.get("retry_after") if isinstance(params, dict) else None
    if isinstance(raw, (int, float)) and raw > 0:
        return min(float(raw) + 1.0, float(MAX_RETRY_AFTER_SEC))
    match = _RETRY_AFTER_RE.search(description or "")
    if match:
        return min(float(int(match.group(1))) + 1.0, float(MAX_RETRY_AFTER_SEC))
    return float(RETRY_WAIT_SEC)


class TelegramClient:
    def __init__(
        self,
        token: Optional[str] = None,
        chat_id: Optional[str] = None,
        session=None,
        sleep=time.sleep,
        clock=time.monotonic,
        min_interval_sec: float = MIN_SEND_INTERVAL_SEC,
    ):
        self.token = (token if token is not None else os.getenv(TOKEN_ENV) or "").strip()
        self.chat_id = (chat_id if chat_id is not None else os.getenv(CHAT_ENV) or "").strip()
        self.session = session or requests
        self.sleep = sleep
        self.clock = clock
        self.min_interval_sec = max(0.0, float(min_interval_sec))
        self._last_sent_at: Optional[float] = None

    @property
    def can_send(self) -> bool:
        return bool(self.token and self.chat_id)

    def _pace(self) -> None:
        if self._last_sent_at is None or self.min_interval_sec <= 0:
            return
        remaining = self.min_interval_sec - (self.clock() - self._last_sent_at)
        if remaining > 0:
            self.sleep(remaining)

    def send(self, text: str) -> None:
        payload = {
            "chat_id": self.chat_id,
            "text": text,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }
        last = ""
        rate_limit_hits = 0
        other_failures = 0
        while True:
            self._pace()
            try:
                response = self.session.post(API_URL.format(token=self.token), data=payload, timeout=TIMEOUT_SEC)
                self._last_sent_at = self.clock()
                if 200 <= response.status_code < 300:
                    return
                try:
                    body = response.json()
                except ValueError:
                    body = {}
                description = body.get("description", "") if isinstance(body, dict) else ""
                last = f"HTTP {response.status_code} {description}".strip()
                if response.status_code == 429:
                    rate_limit_hits += 1
                    wait = _extract_retry_after(body, description)
                    logger.warning(
                        "Telegram: limite de taxa (429, tentativa %s/%s): %s — aguardando %.0fs.",
                        rate_limit_hits,
                        MAX_429_RETRIES,
                        last,
                        wait,
                    )
                    if rate_limit_hits >= MAX_429_RETRIES:
                        raise TelegramError(last)
                    self.sleep(wait)
                    self._last_sent_at = self.clock()
                    continue
            except requests.RequestException as exc:
                self._last_sent_at = self.clock()
                last = type(exc).__name__

            other_failures += 1
            logger.warning("Telegram: envio falhou (tentativa %s/%s): %s", other_failures, ATTEMPTS, last)
            if other_failures >= ATTEMPTS:
                raise TelegramError(last)
            self.sleep(RETRY_WAIT_SEC)
