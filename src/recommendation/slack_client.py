"""
Entrega da recomendação semanal no Slack por Incoming Webhook (spec 020).

O cliente segue o mesmo jeito do aviso do horizon_etl (specs 040/041):
- Faz `POST {"text": ...}` em JSON, com a biblioteca padrão e timeout de 15 s.
- O endereço vem só de `RECOMENDACAO_SLACK_WEBHOOK_URL` e nunca é impresso, nem em
  exceção, nem em `repr`.
- Só envia quando o workflow roda na `main` (`GITHUB_REF_NAME`). Em qualquer outro
  caso, inclusive rodando local, o fluxo fica em prévia.
- Uma recusa ou falta de resposta vira `SlackRefused` / `SlackNoAnswer`. O fluxo
  avisa e segue com código 0.
"""

import json
import os
import urllib.error
import urllib.request
from typing import Callable, Optional

WEBHOOK_ENV = "RECOMENDACAO_SLACK_WEBHOOK_URL"
BRANCH_ENV = "GITHUB_REF_NAME"
NOTIFY_BRANCH = "main"
TIMEOUT_S = 15

WARN_NOT_CONFIGURED = f"::warning::Slack não configurado ({WEBHOOK_ENV} vazio); envio pulado."
NOTICE_OTHER_BRANCH = "::notice::Slack pulado: a branch {branch} não é a main."
WARN_REFUSED = "::warning::Slack recusou a mensagem (HTTP {code}); envio interrompido."
WARN_NO_ANSWER = "::warning::Slack não respondeu; envio interrompido."


class SlackError(Exception):
    """Falha no envio; a mensagem nunca contém o endereço do webhook."""

    @property
    def warning(self) -> str:
        raise NotImplementedError


class SlackRefused(SlackError):
    def __init__(self, code: int):
        super().__init__(f"HTTP {code}")
        self.code = code

    @property
    def warning(self) -> str:
        return WARN_REFUSED.format(code=self.code)


class SlackNoAnswer(SlackError):
    def __init__(self, reason: str = "sem resposta"):
        super().__init__(reason)

    @property
    def warning(self) -> str:
        return WARN_NO_ANSWER


class SlackClient:
    """`skip_reason` vazio quer dizer que pode enviar; senão, é a linha de aviso do pulo."""

    def __init__(
        self,
        webhook_url: Optional[str] = None,
        branch: Optional[str] = None,
        opener: Optional[Callable] = None,
    ):
        self._webhook = (webhook_url if webhook_url is not None else os.getenv(WEBHOOK_ENV) or "").strip()
        self.branch = (branch if branch is not None else os.getenv(BRANCH_ENV) or "").strip()
        self._open = opener or urllib.request.urlopen

    def __repr__(self) -> str:
        configured = "configurado" if self._webhook else "sem webhook"
        return f"SlackClient({configured}, branch={self.branch or '-'})"

    @property
    def skip_reason(self) -> str:
        if not self._webhook:
            return WARN_NOT_CONFIGURED
        if self.branch != NOTIFY_BRANCH:
            return NOTICE_OTHER_BRANCH.format(branch=self.branch or "local")
        return ""

    @property
    def can_send(self) -> bool:
        return not self.skip_reason

    def send(self, text: str) -> None:
        body = json.dumps({"text": text}).encode("utf-8")
        request = urllib.request.Request(
            self._webhook, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with self._open(request, timeout=TIMEOUT_S) as response:
                status = getattr(response, "status", None) or response.getcode()
        except urllib.error.HTTPError as exc:
            raise SlackRefused(exc.code) from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise SlackNoAnswer(type(exc).__name__) from None
        if status != 200:
            raise SlackRefused(status)
