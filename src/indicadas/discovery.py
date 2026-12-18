"""
Descoberta dos scrapers indicados (spec 022, FR-015, research.md R6).

Varre `src/components/sources/indicadas/*.py`, lê os metadados **sem importar nem executar** o arquivo e
passa cada um de novo pela verificação estática (a rede de segurança contra uma falha da revisão). Arquivo
ruim vira "ignorado" com o motivo, e nunca derruba os outros (Constituição, princípio IV).
"""

import ast
import hashlib
import os
from dataclasses import dataclass, field
from typing import List, Tuple

from src.indicadas import static_check

DEFAULT_DIRECTORY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "components", "sources", "indicadas")


@dataclass(frozen=True)
class Scraper:
    fonte_key: str
    nome: str
    orgao: str
    ambito: str
    pagina: str
    navegador: bool
    path: str
    hash: str


@dataclass
class Discovery:
    scrapers: List[Scraper] = field(default_factory=list)
    ignorados: List[Tuple[str, str]] = field(default_factory=list)


def _constants(text: str) -> dict:
    found = {}
    for node in ast.parse(text).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            try:
                found[node.targets[0].id] = ast.literal_eval(node.value)
            except (ValueError, SyntaxError):
                pass
    return found


def discover(directory: str = DEFAULT_DIRECTORY) -> Discovery:
    """Os scrapers válidos da pasta, em ordem de `FONTE_KEY`, e os arquivos ignorados com o motivo."""
    result = Discovery()
    if not os.path.isdir(directory):
        return result
    seen = set()
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".py") or name == "__init__.py":
            continue
        path = os.path.join(directory, name)
        try:
            with open(path, "rb") as handle:
                raw = handle.read()
            text = raw.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            result.ignorados.append((name, f"arquivo ilegível: {exc}"))
            continue
        try:
            constants = _constants(text)
        except SyntaxError as exc:
            result.ignorados.append((name, f"sintaxe inválida: {exc.msg}"))
            continue
        pagina = constants.get("PAGINA") if isinstance(constants.get("PAGINA"), str) else ""
        domain = pagina.split("/")[2] if pagina.count("/") >= 2 else ""
        check = static_check.check(text, domain, existing_keys=seen, expected_key=name[:-3])
        if not check.ok:
            result.ignorados.append((name, check.reason))
            continue
        seen.add(constants["FONTE_KEY"])
        result.scrapers.append(
            Scraper(
                fonte_key=constants["FONTE_KEY"],
                nome=constants["NOME"],
                orgao=constants["ORGAO"],
                ambito=constants["AMBITO"],
                pagina=constants["PAGINA"],
                navegador=bool(constants.get("NAVEGADOR", False)),
                path=path,
                hash=hashlib.sha256(raw).hexdigest(),
            )
        )
    result.scrapers.sort(key=lambda scraper: scraper.fonte_key)
    return result
