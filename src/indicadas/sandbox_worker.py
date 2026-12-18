"""
O que roda DENTRO do subprocesso isolado (spec 022, research.md R4).

Autossuficiente de propósito: roda com `python -I`, sem `src` no caminho e com o ambiente vazio. Lê um
pedido em JSON pela entrada padrão, carrega o scraper com `builtins` reduzidos (sem `open`, `eval`, `exec`,
`getattr`…) e um `__import__` que só aceita a lista permitida, instala o gancho de auditoria (sem rede,
processo, escrita nem leitura fora do Python) e devolve `{"ok", "resultado" | "erro"}` numa linha de JSON.

Limite honesto: o gancho de auditoria do CPython não é fronteira absoluta contra código hostil
determinado. Por isso o scraper não recebe rede nem arquivo (ele só transforma texto) e passa antes pela
verificação estática; as camadas se somam.
"""

import builtins
import json
import os
import resource
import sys
import tempfile

ALLOWED_MODULES = (
    "re", "html", "json", "unicodedata", "datetime", "typing", "dataclasses", "urllib.parse",
    "collections", "itertools", "string", "bs4",
)
BLOCKED_BUILTINS = (
    "open", "eval", "exec", "compile", "getattr", "setattr", "delattr", "globals", "locals", "vars",
    "input", "breakpoint", "exit", "quit", "memoryview", "help",
)
BLOCKED_EVENT_PREFIXES = (
    "socket.", "subprocess.", "ctypes.", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.system",
    "os.popen", "os.kill", "os.remove", "os.rename", "os.replace", "os.mkdir", "os.rmdir", "os.chmod",
    "os.chown", "os.truncate", "os.putenv", "os.unsetenv", "os.symlink", "os.link", "shutil.",
    "pty.", "fcntl.", "mmap.", "sqlite3.", "urllib.Request", "http.client.", "ftplib.", "smtplib.",
)
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC
ARMED = False


def _real(path):
    return os.path.realpath(path)


def _read_roots():
    roots = {sys.prefix, sys.base_prefix, sys.exec_prefix, sys.base_exec_prefix}
    roots.update(path for path in sys.path if path)
    return tuple(_real(root) for root in roots if os.path.exists(root))


def _install_audit_hook():
    roots = _read_roots()
    temp = _real(tempfile.gettempdir())

    def inside(path, bases):
        return any(path == base or path.startswith(base + os.sep) for base in bases)

    def hook(event, args):
        if not ARMED:
            return
        if event.startswith(BLOCKED_EVENT_PREFIXES):
            raise PermissionError(f"bloqueado pelo isolamento: {event}")
        if event == "open":
            target, mode, flags = args[0], args[1], args[2]
            if isinstance(target, int):
                return
            path = _real(os.fsdecode(target))
            writing = bool(flags & WRITE_FLAGS) or any(ch in (mode or "") for ch in "wax+")
            if writing and not inside(path, (temp,)):
                raise PermissionError(f"bloqueado pelo isolamento: escrita em {path}")
            if not writing and not inside(path, roots + (temp,)):
                raise PermissionError(f"bloqueado pelo isolamento: leitura de {path}")

    sys.addaudithook(hook)


def _allowed(name):
    return any(name == allowed or name.startswith(allowed + ".") for allowed in ALLOWED_MODULES)


def _guarded_import(name, globals=None, locals=None, fromlist=(), level=0):
    if level or not _allowed(name):
        raise ImportError(f"import fora da lista: {name}")
    return builtins.__import__(name, globals, locals, fromlist, level)


def _limit_resources(memory_mb, cpu_seconds):
    resource.setrlimit(resource.RLIMIT_AS, (memory_mb * 1024 * 1024,) * 2)
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds + 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def _read_source(path):
    with open(path, "r", encoding="utf-8") as handle:
        return handle.read()


def _load(source, path):
    safe = {key: value for key, value in vars(builtins).items() if key not in BLOCKED_BUILTINS}
    safe["__import__"] = _guarded_import
    namespace = {"__builtins__": safe, "__name__": "scraper_indicado"}
    exec(compile(source, path, "exec"), namespace)
    return namespace


def main():
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    sys.stdout = open(os.devnull, "w", encoding="utf-8")  # print do scraper não pode quebrar o protocolo
    request = json.loads(sys.stdin.read())
    try:
        import bs4  # noqa: F401  (carregado antes do gancho, para as importações do scraper saírem do cache)
        import soupsieve  # noqa: F401

        _limit_resources(int(request.get("memoria_mb", 512)), int(request.get("cpu_segundos", 20)))
        if request.get("diagnostico"):
            reply = {"ok": True, "resultado": {"env": dict(os.environ), "cwd": os.getcwd()}}
        else:
            source = _read_source(request["arquivo"])  # a única leitura do arquivo, antes de armar o gancho
            _install_audit_hook()
            globals()["ARMED"] = True
            namespace = _load(source, request["arquivo"])
            function = namespace.get(request["funcao"])
            if function is None:
                reply = {"ok": False, "erro": f"falta a função {request['funcao']}"}
            else:
                reply = {"ok": True, "resultado": function(request["html"], request["url"])}
        text = json.dumps(reply, ensure_ascii=False)
    except MemoryError:
        text = json.dumps({"ok": False, "erro": "memória esgotada"})
    except BaseException as exc:  # noqa: BLE001  (o worker nunca deixa o erro sem resposta)
        text = json.dumps({"ok": False, "erro": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False)
    out.write(text)
    out.flush()


if __name__ == "__main__":
    main()
