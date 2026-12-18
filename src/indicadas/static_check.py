"""
Verificação estática do scraper gerado (spec 022, contracts/scraper_indicado.md).

Lê a árvore do arquivo com `ast` e **nunca o executa**. Barra o que o código gerado não pode usar (módulos
fora da lista, ambiente, processos, rede, arquivos, execução de texto) e confere as constantes e as funções
do contrato. Uma tentativa barrada aqui conta como falha do pedido.
"""

import ast
import re
from dataclasses import dataclass
from typing import Iterable, List, Optional
from urllib.parse import urlparse

from src import indicadas_store

MAX_SOURCE_BYTES = 40 * 1024

# Módulos que o scraper pode importar (e os submódulos de `bs4`). Só texto e leitura de HTML.
ALLOWED_MODULES = (
    "re", "html", "json", "unicodedata", "datetime", "typing", "dataclasses", "urllib.parse",
    "collections", "itertools", "string", "bs4",
)
BANNED_NAMES = (
    "eval", "exec", "compile", "open", "__import__", "getattr", "setattr", "delattr", "globals", "locals",
    "vars", "input", "breakpoint", "exit", "quit", "memoryview", "__builtins__", "__loader__", "__spec__",
)
BANNED_ATTRIBUTES = ("environ", "environb", "getenv", "system", "popen")
REQUIRED_CONSTANTS = ("NOME", "FONTE_KEY", "ORGAO", "AMBITO", "PAGINA")
KEY_PATTERN = re.compile(r"^[a-z0-9_]{3,40}$")
AMBITO_PATTERN = re.compile(r"^(nacional|institucional|internacional|estadual-[A-Z]{2})$")
REQUIRED_FUNCTION = "extrair_links"
OPTIONAL_FUNCTION = "proxima_pagina"


@dataclass(frozen=True)
class CheckResult:
    ok: bool
    reasons: tuple = ()

    @property
    def reason(self) -> str:
        return "; ".join(self.reasons)


def _module_allowed(name: str) -> bool:
    return any(name == allowed or name.startswith(allowed + ".") for allowed in ALLOWED_MODULES)


def _host(url: str) -> str:
    host = urlparse(url or "").netloc.lower()
    return host[4:] if host.startswith("www.") else host


def _literal_constants(tree: ast.Module, reasons: List[str]) -> dict:
    """As constantes de metadado do módulo; as que não são literais viram motivo."""
    found = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1 or not isinstance(node.targets[0], ast.Name):
            continue
        name = node.targets[0].id
        if name not in REQUIRED_CONSTANTS + ("NAVEGADOR",):
            continue
        try:
            found[name] = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):
            reasons.append(f"{name} não é literal")
    return found


def _check_metadata(constants: dict, expected_domain: str, existing_keys: Iterable[str],
                    expected_key: Optional[str], reasons: List[str]) -> None:
    for name in REQUIRED_CONSTANTS:
        if name not in constants:
            if not any(name in reason for reason in reasons):
                reasons.append(f"falta a constante {name}")
            continue
        value = constants[name]
        if not isinstance(value, str) or not value.strip():
            reasons.append(f"{name} vazio")
    key = constants.get("FONTE_KEY")
    if isinstance(key, str) and key.strip():
        if not KEY_PATTERN.match(key):
            reasons.append("FONTE_KEY fora do padrão ^[a-z0-9_]{3,40}$")
        elif key in indicadas_store.RESERVED_KEYS:
            reasons.append(f"FONTE_KEY reservada: {key}")
        elif key in set(existing_keys):
            reasons.append(f"FONTE_KEY já existe: {key}")
        if expected_key is not None and key != expected_key:
            reasons.append("FONTE_KEY diferente do nome do arquivo")
    ambito = constants.get("AMBITO")
    if isinstance(ambito, str) and ambito.strip() and not AMBITO_PATTERN.match(ambito):
        reasons.append(f"AMBITO inválido: {ambito}")
    pagina = constants.get("PAGINA")
    if isinstance(pagina, str) and pagina.strip():
        if urlparse(pagina).scheme not in ("http", "https"):
            reasons.append("PAGINA não é http(s)")
        elif expected_domain and _host(pagina) != _host("https://" + expected_domain):
            reasons.append("PAGINA de outro domínio")
    if "NAVEGADOR" in constants and not isinstance(constants["NAVEGADOR"], bool):
        reasons.append("NAVEGADOR precisa ser True ou False")


def _check_functions(tree: ast.Module, reasons: List[str]) -> None:
    functions = {node.name: node for node in tree.body if isinstance(node, ast.FunctionDef)}
    if REQUIRED_FUNCTION not in functions:
        reasons.append(f"falta a função {REQUIRED_FUNCTION}")
    for name in (REQUIRED_FUNCTION, OPTIONAL_FUNCTION):
        function = functions.get(name)
        if function is not None and len(function.args.args) != 2:
            reasons.append(f"{name} precisa de 2 parâmetros")


def _check_module_level(tree: ast.Module, reasons: List[str]) -> None:
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom, ast.FunctionDef, ast.Assign, ast.AnnAssign)):
            continue
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            continue  # docstring
        if "código no nível do módulo" not in reasons:
            reasons.append("código no nível do módulo")


def _check_tree(tree: ast.Module, reasons: List[str]) -> None:
    seen = set()

    def add(reason: str) -> None:
        if reason not in seen:
            seen.add(reason)
            reasons.append(reason)

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if not _module_allowed(alias.name):
                    add(f"import fora da lista: {alias.name}")
        elif isinstance(node, ast.ImportFrom):
            if node.level or not node.module or not _module_allowed(node.module):
                add(f"import fora da lista: {'.' * node.level}{node.module or ''}")
            if any(alias.name == "*" for alias in node.names):
                add("import * não é permitido")
        elif isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            add(f"nome proibido: {node.id}")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") or node.attr in BANNED_ATTRIBUTES:
                add(f"atributo proibido: {node.attr}")


def check(
    source_text: str,
    expected_domain: str,
    existing_keys: Iterable[str] = (),
    expected_key: Optional[str] = None,
) -> CheckResult:
    """Valida o texto do scraper sem executá-lo; `reasons` traz todos os motivos juntos."""
    if len(source_text.encode("utf-8")) > MAX_SOURCE_BYTES:
        return CheckResult(False, ("arquivo acima de 40 KB",))
    try:
        tree = ast.parse(source_text)
    except SyntaxError as exc:
        return CheckResult(False, (f"sintaxe inválida: {exc.msg}",))
    reasons: List[str] = []
    _check_tree(tree, reasons)
    _check_module_level(tree, reasons)
    constants = _literal_constants(tree, reasons)
    _check_metadata(constants, expected_domain, existing_keys, expected_key, reasons)
    _check_functions(tree, reasons)
    return CheckResult(not reasons, tuple(reasons))
