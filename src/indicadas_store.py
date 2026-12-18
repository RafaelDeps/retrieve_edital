"""
Registro de pedidos e fontes indicadas (spec 022): `registry/fontes_indicadas.json`.

Cada indicação da comunidade vira um *pedido* de geração de scraper; cada scraper aprovado em PR vira uma
*fonte* com a saúde da leitura diária. O arquivo é versionado (os workflows já fazem `git add registry/`).

Só funções de módulo, com `today` injetado em tudo, no estilo do `rejection_store`. Aqui moram também as
funções puras sobre endereços e as travas que não precisam de IA (domínio coberto, host genérico, página
duplicada), antes no cadastro da spec 015.
"""

import json
import logging
import os
import tempfile
from datetime import date
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, urlunparse

logger = logging.getLogger(__name__)

DEFAULT_PATH = "registry/fontes_indicadas.json"
VERSION = 1

# Estados do pedido (contracts/estados_indicacao.md).
PENDENTE = "pendente"
GERANDO = "gerando"
PR_ABERTO = "pr_aberto"
APROVADO = "aprovado"
NAO_SUPORTADO = "nao_suportado"
BARRADO = "barrado"
FECHADO_SEM_MERGE = "fechado_sem_merge"

TRANSITIONS = {
    PENDENTE: {GERANDO, PENDENTE, NAO_SUPORTADO, BARRADO},
    GERANDO: {PR_ABERTO, PENDENTE, NAO_SUPORTADO},
    PR_ABERTO: {APROVADO, FECHADO_SEM_MERGE},
    APROVADO: set(),
    NAO_SUPORTADO: set(),
    BARRADO: set(),
    FECHADO_SEM_MERGE: set(),
}
# Estados em que o pedido ainda "ocupa" a página: indicar a mesma página de novo é duplicata.
BLOCKING_STATES = (PENDENTE, GERANDO, PR_ABERTO, APROVADO)

TIPO_NOVA = "nova"
TIPO_CORRECAO = "correcao"
ORIGEM_INDICACAO = "indicacao"
ORIGEM_FORMULARIO = "formulario_fonte"
ORIGEM_SAUDE = "saude"

FONTE_ATIVA = "ativa"
FONTE_DESATIVADA = "desativada"

DISCOVERY_FORM = "formulario"
DISCOVERY_DEDUCTION = "deducao"
PENDING_AI = "IA indisponível"

BLOCK_COVERED = "coberto por fonte própria"
BLOCK_GENERIC = "host genérico"
BLOCK_DUPLICATE = "página já cadastrada"

# Chaves de fonte que um scraper indicado não pode usar.
RESERVED_KEYS = (
    "fapes", "finep", "conif", "prppg_ifes", "proex_ifes", "capes", "cnpq", "horizon", "mcti",
    "comunidade", "indicadas", "fontes_comunidade",
)

# Domínios (e caminhos) que já têm fonte própria. O www.gov.br não entra inteiro: outros ministérios
# podem ser fontes legítimas.
COVERED_PREFIXES = (
    "fapes.es.gov.br",
    "finep.gov.br",
    "www.gov.br/cnpq",
    "www.gov.br/capes",
    "www.gov.br/mcti",
    "portal.conif.org.br",
    "sigpesq.ifes.edu.br",
    "proex.ifes.edu.br",
    "agifes.ifes.edu.br",
    "prppg.ifes.edu.br",
    "ec.europa.eu",
)
# Hosts de arquivos, formulários e redes sociais: não são página de editais de uma instituição.
GENERIC_HOSTS = (
    "docs.google.com",
    "drive.google.com",
    "forms.gle",
    "github.com",
    "instagram.com",
    "facebook.com",
    "linkedin.com",
    "youtube.com",
    "bit.ly",
)

# Variáveis de ambiente (research.md R9) e seus padrões.
ATTEMPTS_PER_DAY_ENV = "INDICADAS_TENTATIVAS_DIA"
MAX_PRS_OPEN_ENV = "INDICADAS_MAX_PRS_ABERTOS"
MAX_PRS_WEEK_ENV = "INDICADAS_MAX_PRS_SEMANA"
MAX_PER_RUN_ENV = "INDICADAS_MAX_POR_EXECUCAO"
DAYS_WITHOUT_READING_ENV = "INDICADAS_DIAS_SEM_LEITURA"
REPORT_MAX_ENV = "INDICADAS_RELATORIO_MAX"
MAX_LINKS_PER_SOURCE_ENV = "INDICADAS_MAX_LINKS_POR_FONTE"
MAX_LINKS_PER_RUN_ENV = "INDICADAS_MAX_LINKS_POR_EXECUCAO"
MAX_PAGES_ENV = "INDICADAS_MAX_PAGINAS"
CLOSED_TTL_ENV = "INDICADAS_TTL_ENCERRADO_DIAS"
MAX_CONFIRMATIONS_ENV = "INDICADAS_MAX_CONFIRMACOES"
MAX_CANDIDATES_ENV = "INDICADAS_MAX_CANDIDATAS"
BROWSER_ENV = "INDICADAS_NAVEGADOR"

DEFAULTS = {
    ATTEMPTS_PER_DAY_ENV: 3,
    MAX_PRS_OPEN_ENV: 5,
    MAX_PRS_WEEK_ENV: 3,
    MAX_PER_RUN_ENV: 2,
    DAYS_WITHOUT_READING_ENV: 14,
    REPORT_MAX_ENV: 3,
    MAX_LINKS_PER_SOURCE_ENV: 5,
    MAX_LINKS_PER_RUN_ENV: 20,
    MAX_PAGES_ENV: 2,
    CLOSED_TTL_ENV: 365,
    MAX_CONFIRMATIONS_ENV: 2,
    MAX_CANDIDATES_ENV: 5,
}
BROWSER_OFF_VALUES = ("0", "false", "nao", "não", "no", "off")

Registry = Dict[str, Any]


class IndicadasStoreError(Exception):
    """Registro ilegível ou transição inválida: o fluxo vira Falha e o arquivo não é regravado."""


# ---- configuração ---------------------------------------------------------------------------------


def setting(name: str, environ=os.environ) -> int:
    """Valor inteiro positivo da variável; inválido ou ≤ 0 usa o padrão, com aviso."""
    default = DEFAULTS[name]
    raw = environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value <= 0:
        logger.warning("%s inválido (%r); usando o padrão %s.", name, raw, default)
        return default
    return value


def browser_enabled(environ=os.environ) -> bool:
    return (environ.get(BROWSER_ENV) or "").strip().lower() not in BROWSER_OFF_VALUES


# ---- arquivo ---------------------------------------------------------------------------------------


def empty() -> Registry:
    return {"versao": VERSION, "pedidos": {}, "fontes": {}}


def load(path: str = DEFAULT_PATH) -> Registry:
    """Registro do disco; arquivo ausente = vazio; JSON inválido ou de forma errada levanta o erro."""
    if not os.path.exists(path):
        return empty()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise IndicadasStoreError(f"registro ilegível em {path}: {exc}") from exc
    if (
        not isinstance(data, dict)
        or not isinstance(data.get("pedidos"), dict)
        or not isinstance(data.get("fontes"), dict)
    ):
        raise IndicadasStoreError(f"registro ilegível em {path}: esperado um objeto com pedidos e fontes")
    data.setdefault("versao", VERSION)
    return data


def save(data: Registry, path: str = DEFAULT_PATH) -> None:
    """Gravação atômica: arquivo temporário na mesma pasta e `os.replace`."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    handle, temp_path = tempfile.mkstemp(prefix=".fontes_indicadas.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=1, sort_keys=True)
            stream.write("\n")
        os.replace(temp_path, path)
    except BaseException:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


# ---- URLs ------------------------------------------------------------------------------------------


def canonical_page(url: str) -> str:
    """URL sem fragmento, esquema e host minúsculos, sem barras finais repetidas."""
    parsed = urlparse((url or "").strip())
    path = parsed.path or "/"
    while path.endswith("//"):
        path = path[:-1]
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.params, parsed.query, ""))


def page_identity(url: str) -> str:
    """Para comparar páginas: `/editais` = `/editais/`, com e sem `www.`, `http` ou `https`."""
    canonical = canonical_page(url)
    parsed = urlparse(canonical)
    host = parsed.netloc[4:] if parsed.netloc.startswith("www.") else parsed.netloc
    return urlunparse(parsed._replace(scheme="https", netloc=host, path=parsed.path.rstrip("/") or "/"))


def domain_of(url: str) -> str:
    return urlparse((url or "").strip()).netloc.lower()


def _host_matches(host: str, expected: str) -> bool:
    return host == expected or host.endswith("." + expected)


def is_covered(url: str) -> bool:
    """A URL é de um domínio (ou caminho) que já tem fonte própria."""
    parsed = urlparse((url or "").strip())
    host, path = parsed.netloc.lower(), parsed.path.lower()
    for prefix in COVERED_PREFIXES:
        prefix_host, _, prefix_path = prefix.partition("/")
        if not _host_matches(host, prefix_host):
            continue
        if not prefix_path or path == "/" + prefix_path or path.startswith("/" + prefix_path + "/"):
            return True
    return False


def is_generic(url: str) -> bool:
    host = domain_of(url)
    return any(_host_matches(host, generic) for generic in GENERIC_HOSTS)


# ---- pedidos ---------------------------------------------------------------------------------------


def pedido_id(issue: Optional[int] = None, fonte_key: Optional[str] = None, n: Optional[int] = None) -> str:
    """`i<issue>` para indicação; `c<fonte_key>-<n>` para correção."""
    if issue is not None:
        return f"i{issue}"
    return f"c{fonte_key}-{n}"


def add_pedido(
    data: Registry,
    id: str,
    tipo: str,
    origem: str,
    pagina: str,
    instituicao: str,
    issue: Optional[int],
    today: date,
    estado: str = PENDENTE,
    motivo: str = "",
    fonte_key: Optional[str] = None,
) -> Dict[str, Any]:
    """Cria o pedido; um id já existente devolve o que está lá (a issue é a mesma)."""
    existing = data["pedidos"].get(id)
    if existing is not None:
        return existing
    pedido = {
        "id": id,
        "tipo": tipo,
        "issue": issue,
        "origem": origem,
        "instituicao": instituicao or "",
        "pagina": canonical_page(pagina),
        "identidade": page_identity(pagina),
        "estado": estado,
        "motivo": motivo,
        "criado_em": today.isoformat(),
        "tentativas": [],
        "pr": None,
        "pr_url": None,
        "resposta_enviada": None,
        "fonte_key": fonte_key,
        "codigo_hash": None,
        "atualizado_em": today.isoformat(),
    }
    data["pedidos"][id] = pedido
    return pedido


def transition(data: Registry, id: str, estado: str, today: date, motivo: str = "") -> Dict[str, Any]:
    """Muda o estado seguindo `TRANSITIONS`; transição inválida levanta o erro."""
    pedido = data["pedidos"][id]
    if estado not in TRANSITIONS.get(pedido["estado"], set()):
        raise IndicadasStoreError(f"transição inválida do pedido {id}: {pedido['estado']} → {estado}")
    pedido["estado"] = estado
    pedido["motivo"] = motivo
    pedido["atualizado_em"] = today.isoformat()
    return pedido


def attempts_today(pedido: Dict[str, Any], today: date) -> int:
    return sum(1 for attempt in pedido.get("tentativas", []) if attempt.get("dia") == today.isoformat())


def record_attempt(pedido: Dict[str, Any], today: date, falha: str) -> Dict[str, Any]:
    attempt = {"dia": today.isoformat(), "n": attempts_today(pedido, today) + 1, "falha": falha}
    pedido.setdefault("tentativas", []).append(attempt)
    return attempt


def pending(data: Registry) -> List[Dict[str, Any]]:
    """Pedidos à espera da vez, na ordem de chegada."""
    waiting = [p for p in data["pedidos"].values() if p["estado"] == PENDENTE]
    return sorted(waiting, key=lambda p: (p["criado_em"], p["id"]))


# ---- travas sem IA ---------------------------------------------------------------------------------


def creation_block(data: Registry, page_url: str) -> Optional[str]:
    """Por que a página não pode virar pedido (sem IA), ou None."""
    if is_covered(page_url):
        return BLOCK_COVERED
    if is_generic(page_url):
        return BLOCK_GENERIC
    identity = page_identity(page_url)
    for pedido in data["pedidos"].values():
        if pedido["identidade"] == identity and pedido["estado"] in BLOCKING_STATES:
            return BLOCK_DUPLICATE
    for fonte in data["fontes"].values():
        if page_identity(fonte.get("pagina", "")) == identity:
            return BLOCK_DUPLICATE
    return None


# Erros de leitura de uma página, como aparecem em `ultimo_erro` e no `[flow-stats]`.
ERROR_EMPTY = "sem links"
ERROR_SCRAPER_PREFIX = "erro do scraper: "


# ---- fontes (scrapers aprovados) ----------------------------------------------------------------------

ERROR_NETWORK_PREFIX = "rede: "
OPEN_REQUEST_STATES = (PENDENTE, GERANDO, PR_ABERTO)


def add_fonte(data: Registry, key: str, pagina: str, codigo_hash: str, today: date) -> Dict[str, Any]:
    """Entrada ativa de um scraper recém-aprovado (o arquivo apareceu em `indicadas/`)."""
    fonte = {
        "fonte_key": key,
        "pagina": pagina,
        "estado": FONTE_ATIVA,
        "ultima_leitura_em": None,
        "dias_sem_leitura": 0,
        "ultimo_erro": "",
        "codigo_hash": codigo_hash,
        "desativada_em": None,
        "motivo_desativacao": "",
        "pedido_correcao": None,
        "aviso_desativacao_em": None,
        "criada_em": today.isoformat(),
    }
    data["fontes"][key] = fonte
    return fonte


def record_read(
    data: Registry, key: str, ok: bool, error: str, today: date, max_days: int, had_turn: bool = True,
) -> bool:
    """
    Grava a leitura do dia de um scraper e devolve True quando ele passou de `max_days` dias seguidos sem
    ler nenhum edital (o chamador desativa). Link lido, mesmo já conhecido, zera o contador. Página que
    não abriu (`rede: …`) não conta: não prova que o scraper quebrou.

    `had_turn=False` (links novos cortados pelo teto por execução) não avança `ultima_leitura_em`: o scraper
    fica na frente da fila na próxima execução (rodízio, como na spec 015).
    """
    fonte = data["fontes"][key]
    if ok:
        if had_turn:
            fonte["ultima_leitura_em"] = today.isoformat()
        fonte["dias_sem_leitura"] = 0
        fonte["ultimo_erro"] = ""
        return False
    fonte["ultimo_erro"] = error
    if error.startswith(ERROR_NETWORK_PREFIX):
        return False
    fonte["dias_sem_leitura"] = int(fonte.get("dias_sem_leitura") or 0) + 1
    return fonte["dias_sem_leitura"] >= max_days


def disable(data: Registry, key: str, motivo: str, today: date) -> Dict[str, Any]:
    fonte = data["fontes"][key]
    fonte["estado"] = FONTE_DESATIVADA
    fonte["desativada_em"] = today.isoformat()
    fonte["motivo_desativacao"] = motivo
    return fonte


def reactivate(data: Registry, key: str, codigo_hash: str, today: date) -> Dict[str, Any]:
    """A correção foi aprovada: a fonte volta a ler, com o contador zerado."""
    fonte = data["fontes"][key]
    fonte.update({
        "estado": FONTE_ATIVA, "dias_sem_leitura": 0, "ultimo_erro": "", "codigo_hash": codigo_hash,
        "desativada_em": None, "motivo_desativacao": "", "pedido_correcao": None, "aviso_desativacao_em": None,
    })
    return fonte


def open_correction(data: Registry, key: str) -> Optional[Dict[str, Any]]:
    """O pedido de correção ainda em andamento da fonte, se houver (no máximo um)."""
    for pedido in data["pedidos"].values():
        if pedido["tipo"] == TIPO_CORRECAO and pedido.get("fonte_key") == key and pedido["estado"] in OPEN_REQUEST_STATES:
            return pedido
    return None


def enqueue_correction(data: Registry, key: str, today: date, motivo: str) -> Optional[Dict[str, Any]]:
    """Pedido de correção da fonte; None quando já há um em andamento."""
    if open_correction(data, key) is not None:
        return None
    count = sum(1 for p in data["pedidos"].values() if p["tipo"] == TIPO_CORRECAO and p.get("fonte_key") == key)
    fonte = data["fontes"][key]
    pedido = add_pedido(
        data, pedido_id(fonte_key=key, n=count + 1), TIPO_CORRECAO, ORIGEM_SAUDE, fonte["pagina"],
        fonte.get("instituicao") or "", None, today, fonte_key=key, motivo=motivo,
    )
    fonte["pedido_correcao"] = pedido["id"]
    return pedido
