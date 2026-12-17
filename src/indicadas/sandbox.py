"""
Executa a função de um scraper gerado num subprocesso isolado (spec 022, FR-011, FR-013 e research.md R4).

O processo do coletor **nunca importa** o arquivo do scraper: manda o HTML por JSON e recebe os links. O
subprocesso roda com `python -I`, ambiente vazio, pasta temporária, limites de memória e de CPU, tempo
máximo de parede e saída limitada (ver `sandbox_worker.py`).
"""

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from typing import Any, Optional

WORKER_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sandbox_worker.py")
DEFAULT_TIMEOUT_SEC = 20
DEFAULT_MEMORY_MB = 512
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
MAX_LINKS = 500
LINKS_FUNCTION = "extrair_links"
NEXT_PAGE_FUNCTION = "proxima_pagina"
INVALID = "resultado inválido"


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    resultado: Any = None
    erro: str = ""


def _http(url: Any) -> bool:
    return isinstance(url, str) and url.startswith(("http://", "https://"))


def validate_result(function: str, result: Any) -> Optional[str]:
    """Motivo de o resultado ser inválido, ou None."""
    if function == NEXT_PAGE_FUNCTION:
        return None if result is None or _http(result) else f"{INVALID}: a próxima página precisa ser URL http(s) ou None"
    if not isinstance(result, list):
        return f"{INVALID}: esperada uma lista de links"
    if len(result) > MAX_LINKS:
        return f"mais de {MAX_LINKS} links"
    for item in result:
        if not isinstance(item, dict) or not isinstance(item.get("texto"), str) or not _http(item.get("url")):
            return f"{INVALID}: cada link precisa ser {{url http(s), texto}}"
    return None


def run_function(
    path: str,
    function: str,
    html: str,
    url: str,
    timeout: int = DEFAULT_TIMEOUT_SEC,
    memory_mb: int = DEFAULT_MEMORY_MB,
    diagnostico: bool = False,
) -> SandboxResult:
    """Roda `function(html, url)` do arquivo; nunca levanta, devolve o motivo em `erro`."""
    request = json.dumps(
        {"arquivo": path, "funcao": function, "html": html, "url": url, "memoria_mb": memory_mb,
         "cpu_segundos": timeout, "diagnostico": diagnostico},
        ensure_ascii=False,
    )
    with tempfile.TemporaryDirectory(prefix="indicadas_") as workdir:
        try:
            done = subprocess.run(
                [sys.executable, "-I", WORKER_PATH],
                input=request.encode("utf-8"),
                capture_output=True,
                timeout=timeout,
                env={},
                cwd=workdir,
            )
        except subprocess.TimeoutExpired:
            return SandboxResult(False, erro=f"tempo esgotado ({timeout}s)")
        except OSError as exc:
            return SandboxResult(False, erro=f"isolamento indisponível: {exc}")
    if len(done.stdout) > MAX_OUTPUT_BYTES:
        return SandboxResult(False, erro="saída acima de 2 MB")
    try:
        reply = json.loads(done.stdout.decode("utf-8"))
    except ValueError:
        tail = (done.stderr or b"").decode("utf-8", "replace").strip().splitlines()[-1:] or ["sem resposta"]
        if "MemoryError" in tail[0] or done.returncode in (-9, -11):
            return SandboxResult(False, erro="memória esgotada")
        return SandboxResult(False, erro=f"o isolamento não respondeu (código {done.returncode}): {tail[0]}")
    if not reply.get("ok"):
        return SandboxResult(False, erro=str(reply.get("erro") or "erro sem descrição"))
    if not diagnostico:
        problem = validate_result(function, reply.get("resultado"))
        if problem:
            return SandboxResult(False, erro=problem)
    return SandboxResult(True, resultado=reply.get("resultado"))
