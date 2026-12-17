"""
Cadastro das fontes da comunidade (spec 015): `registry/fontes_comunidade.json`.

Quando uma indicação da comunidade (spec 009) é publicada, a página onde a
instituição lista os editais vira uma fonte lida todo dia. Este módulo guarda
essas fontes e as regras que valem para elas:

- travas de criação: domínio já coberto por fonte própria, host genérico, página
  já cadastrada, teto por domínio e teto semanal (`creation_block`);
- estados `ativa`, `pendente` e `desativada`;
- saúde contada por dia: 14 dias seguidos com falha desativam a fonte
  (`record_read`). Reativar é editar `estado` para `ativa` no JSON.

Só funções de módulo, com `today` injetado em tudo, no estilo do
`rejection_store`. O arquivo é versionado (os workflows já fazem
`git add registry/`) e pode ser editado à mão.
"""

import json
import logging
import os
import tempfile
from datetime import date
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse, urlunparse

logger = logging.getLogger(__name__)

DEFAULT_PATH = "registry/fontes_comunidade.json"

STATE_ACTIVE = "ativa"
STATE_PENDING = "pendente"
STATE_DISABLED = "desativada"

DISCOVERY_FORM = "formulario"
DISCOVERY_DEDUCTION = "deducao"
# De onde a fonte veio (spec 018): promoção de uma indicação de edital (spec 015)
# ou o formulário "Indicar fonte de editais" do portal.
ORIGIN_INDICATION = "indicacao"
ORIGIN_FORM_SOURCE = "formulario_fonte"

BLOCK_COVERED = "coberto por fonte própria"
BLOCK_GENERIC = "host genérico"
BLOCK_DUPLICATE = "página já cadastrada"
BLOCK_DOMAIN_CAP = "teto por domínio"
BLOCK_WEEKLY_CAP = "teto semanal"
PENDING_AI = "IA indisponível"

ERROR_EMPTY = "sem links"
ERROR_NETWORK_PREFIX = "rede: "

WEEK_DAYS = 7

# Domínios (e caminhos) que já têm fonte própria. O www.gov.br não entra
# inteiro: outros ministérios podem ser fontes legítimas da comunidade.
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
# Hosts de arquivos, formulários e redes sociais: não são página de editais de
# uma instituição.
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

# Variáveis de ambiente (contracts/ai-and-flow-stats.md) e seus padrões.
MAX_NEW_PER_WEEK_ENV = "FONTES_COMUNIDADE_MAX_NOVAS_SEMANA"
MAX_PER_DOMAIN_ENV = "FONTES_COMUNIDADE_MAX_POR_DOMINIO"
MAX_CANDIDATES_ENV = "FONTES_COMUNIDADE_MAX_CANDIDATAS"
MAX_CONFIRMATIONS_ENV = "FONTES_COMUNIDADE_MAX_CONFIRMACOES"
MAX_LINKS_PER_SOURCE_ENV = "FONTES_COMUNIDADE_MAX_LINKS_POR_FONTE"
MAX_LINKS_PER_RUN_ENV = "FONTES_COMUNIDADE_MAX_LINKS_POR_EXECUCAO"
MAX_PAGES_ENV = "FONTES_COMUNIDADE_MAX_PAGINAS"
FAILURE_DAYS_ENV = "FONTES_COMUNIDADE_DIAS_FALHA"
CLOSED_TTL_ENV = "FONTES_COMUNIDADE_TTL_ENCERRADO_DIAS"
BROWSER_ENV = "FONTES_COMUNIDADE_NAVEGADOR"
MAX_FORMS_ENV = "FONTES_COMUNIDADE_MAX_FORMULARIOS"

DEFAULTS = {
    MAX_NEW_PER_WEEK_ENV: 5,
    MAX_PER_DOMAIN_ENV: 3,
    MAX_CANDIDATES_ENV: 5,
    MAX_CONFIRMATIONS_ENV: 2,
    MAX_LINKS_PER_SOURCE_ENV: 5,
    MAX_LINKS_PER_RUN_ENV: 20,
    MAX_PAGES_ENV: 2,
    FAILURE_DAYS_ENV: 14,
    CLOSED_TTL_ENV: 365,
    MAX_FORMS_ENV: 5,
}
BROWSER_OFF_VALUES = ("0", "false", "nao", "não", "no", "off")

Registry = Dict[str, Dict[str, Any]]


class CommunitySourcesError(Exception):
    """Cadastro ilegível: o fluxo vira Falha e o arquivo não é regravado."""


# ---- configuração ---------------------------------------------------------------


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
    """Segunda tentativa com Playwright quando o HTML não traz links (padrão: ligada)."""
    return (environ.get(BROWSER_ENV) or "1").strip().lower() not in BROWSER_OFF_VALUES


# ---- arquivo -----------------------------------------------------------------------


def load(path: str = DEFAULT_PATH) -> Registry:
    """Cadastro do disco; arquivo ausente = vazio; JSON inválido levanta o erro."""
    if not os.path.exists(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise CommunitySourcesError(f"cadastro ilegível em {path}: {exc}") from exc
    if not isinstance(data, dict) or not all(isinstance(v, dict) for v in data.values()):
        raise CommunitySourcesError(f"cadastro ilegível em {path}: esperado um objeto de fontes")
    return data


def save(data: Registry, path: str = DEFAULT_PATH) -> None:
    """Gravação atômica: arquivo temporário na mesma pasta e `os.replace`."""
    folder = os.path.dirname(path) or "."
    os.makedirs(folder, exist_ok=True)
    handle, temp_path = tempfile.mkstemp(prefix=".fontes_comunidade.", suffix=".tmp", dir=folder)
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False, indent=1, sort_keys=True)
            stream.write("\n")
        os.replace(temp_path, path)
    except BaseException:
        if os.path.exists(temp_path):
            os.remove(temp_path)
        raise


# ---- URLs --------------------------------------------------------------------------


def canonical_page(url: str) -> str:
    """URL sem fragmento, esquema e host minúsculos, sem barras finais repetidas."""
    parsed = urlparse((url or "").strip())
    path = parsed.path or "/"
    while path.endswith("//"):
        path = path[:-1]
    return urlunparse(
        (parsed.scheme.lower(), parsed.netloc.lower(), path, parsed.params, parsed.query, "")
    )


def page_identity(url: str) -> str:
    """
    Para comparar páginas: `/editais` e `/editais/` são a mesma, e também
    (spec 018) o endereço com e sem `www.` e com `http` ou `https`.
    """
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


# ---- consultas ---------------------------------------------------------------------


def find(data: Registry, page_url: str) -> Optional[str]:
    """Chave da fonte cadastrada para a página (qualquer estado), ou None."""
    identity = page_identity(page_url)
    for key in data:
        if page_identity(key) == identity:
            return key
    return None


def active(data: Registry) -> List[Dict[str, Any]]:
    """Fontes ativas, da lida há mais tempo para a mais recente (nunca lida primeiro)."""
    entries = [entry for entry in data.values() if entry.get("estado") == STATE_ACTIVE]
    return sorted(entries, key=lambda entry: (entry.get("ultima_leitura_em") or "", entry.get("pagina", "")))


def pending(data: Registry) -> List[Dict[str, Any]]:
    """Fontes pendentes, das mais antigas para as mais novas."""
    entries = [entry for entry in data.values() if entry.get("estado") == STATE_PENDING]
    return sorted(entries, key=lambda entry: (entry.get("criada_em") or "", entry.get("pagina", "")))


def _days_since(iso_day: str, today: date) -> Optional[int]:
    try:
        return (today - date.fromisoformat(iso_day)).days
    except (TypeError, ValueError):
        return None


def activated_this_week(data: Registry, today: date) -> int:
    """Fontes ativadas nos últimos 7 dias (hoje incluído): a janela do teto semanal."""
    count = 0
    for entry in data.values():
        days = _days_since(entry.get("ativada_em") or "", today)
        if days is not None and 0 <= days < WEEK_DAYS:
            count += 1
    return count


def weekly_cap_reached(data: Registry, today: date, environ=os.environ) -> bool:
    return activated_this_week(data, today) >= setting(MAX_NEW_PER_WEEK_ENV, environ)


def creation_block(
    data: Registry,
    page_url: str,
    today: date,
    check_weekly: bool = True,
    environ=os.environ,
    allow_disabled: bool = False,
) -> Optional[str]:
    """
    Por que a página não pode virar fonte agora, ou None.

    "teto semanal" não descarta a fonte: ela entra como `pendente` e é ativada
    numa execução seguinte. Os outros motivos impedem a criação.

    `allow_disabled` (formulário de fonte, spec 018): página desativada não conta
    como já cadastrada; confirmada de novo, ela é reativada.
    """
    if is_covered(page_url):
        return BLOCK_COVERED
    if is_generic(page_url):
        return BLOCK_GENERIC
    existing = find(data, page_url)
    if existing is not None and not (allow_disabled and data[existing].get("estado") == STATE_DISABLED):
        return BLOCK_DUPLICATE
    domain = domain_of(page_url)
    same_domain = [
        entry for entry in data.values()
        if entry.get("dominio") == domain and entry.get("estado") != STATE_DISABLED
    ]
    if len(same_domain) >= setting(MAX_PER_DOMAIN_ENV, environ):
        return BLOCK_DOMAIN_CAP
    if check_weekly and weekly_cap_reached(data, today, environ):
        return BLOCK_WEEKLY_CAP
    return None


# ---- mudanças ----------------------------------------------------------------------


def add(
    data: Registry,
    page_url: str,
    instituicao: str,
    issue: Optional[int],
    edital_origem: str,
    descoberta: str,
    today: date,
    pending_reason: str = "",
    origem: str = ORIGIN_INDICATION,
    tipo_oferta: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Cadastra a fonte: `ativa`, ou `pendente` quando há motivo de pendência."""
    page = canonical_page(page_url)
    day = today.isoformat()
    entry = {
        "pagina": page,
        "dominio": domain_of(page),
        "instituicao": (instituicao or "").strip(),
        "issue": issue,
        "edital_origem": edital_origem,
        "descoberta": descoberta,
        "estado": STATE_PENDING if pending_reason else STATE_ACTIVE,
        "criada_em": day,
        "ativada_em": "" if pending_reason else day,
        "dica": {"seletor_css": "", "padrao_link": ""},
        "ultima_leitura_em": "",
        "ultimo_sucesso_em": "",
        "dias_falha_seguidos": 0,
        "ultima_falha_em": "",
        "ultimo_erro": "",
        "motivo_pendencia": pending_reason,
        "desativada_em": "",
        "motivo_desativacao": "",
        "origem": origem,
        "tipo_oferta": list(tipo_oferta or []),
        "aviso_desativacao_em": "",
    }
    data[page] = entry
    logger.info(
        "Fonte da comunidade cadastrada (%s): %s [%s].",
        entry["estado"], page, pending_reason or descoberta,
    )
    return entry


def activate(data: Registry, page: str, today: date) -> Dict[str, Any]:
    entry = data[page]
    entry["estado"] = STATE_ACTIVE
    entry["ativada_em"] = today.isoformat()
    entry["motivo_pendencia"] = ""
    logger.info("Fonte da comunidade ativada: %s.", page)
    return entry


def reactivate(
    data: Registry, page: str, issue: Optional[int], today: date, tipo_oferta: Optional[List[str]] = None
) -> Dict[str, Any]:
    """
    Fonte desativada indicada de novo pelo formulário (spec 018): volta a ativa,
    com a saúde zerada e o aviso de desativação liberado para a próxima vez.
    """
    entry = data[page]
    entry.update(
        estado=STATE_ACTIVE,
        ativada_em=today.isoformat(),
        issue=issue,
        origem=ORIGIN_FORM_SOURCE,
        motivo_pendencia="",
        desativada_em="",
        motivo_desativacao="",
        dias_falha_seguidos=0,
        ultima_falha_em="",
        ultimo_erro="",
        aviso_desativacao_em="",
    )
    if tipo_oferta is not None:
        entry["tipo_oferta"] = list(tipo_oferta)
    logger.info("Fonte da comunidade reativada pelo formulário: %s.", page)
    return entry


def disable(data: Registry, page: str, motivo: str, today: date) -> Dict[str, Any]:
    entry = data[page]
    entry["estado"] = STATE_DISABLED
    entry["desativada_em"] = today.isoformat()
    entry["motivo_desativacao"] = motivo
    logger.warning("Fonte da comunidade desativada: %s (%s).", page, motivo)
    return entry


def record_read(
    data: Registry,
    page: str,
    ok: bool,
    erro: str,
    today: date,
    max_days: int,
    had_turn: bool = True,
) -> Optional[str]:
    """
    Registra a leitura do dia e devolve o motivo quando a fonte foi desativada.

    Sucesso zera o contador. Falha soma 1 só no primeiro registro do dia (o CI
    pode rodar mais de uma vez por dia). Fonte reativada à mão (estado `ativa`
    com `desativada_em` preenchido) começa do zero.

    `had_turn=False`: a página foi lida, mas o teto por execução deixou links
    novos dela de fora; `ultima_leitura_em` não muda, para a fonte ser lida
    primeiro na próxima execução (rodízio).
    """
    entry = data[page]
    day = today.isoformat()
    if entry.get("estado") == STATE_ACTIVE and entry.get("desativada_em"):
        entry["dias_falha_seguidos"] = 0
        entry["ultima_falha_em"] = ""
        entry["desativada_em"] = ""
        entry["motivo_desativacao"] = ""
    if had_turn:
        entry["ultima_leitura_em"] = day
    if ok:
        entry["ultimo_sucesso_em"] = day
        entry["dias_falha_seguidos"] = 0
        entry["ultimo_erro"] = ""
        return None
    if entry.get("ultima_falha_em") != day:
        entry["dias_falha_seguidos"] = int(entry.get("dias_falha_seguidos") or 0) + 1
        entry["ultima_falha_em"] = day
    entry["ultimo_erro"] = erro
    if entry["dias_falha_seguidos"] >= max_days:
        motivo = f"{max_days} dias seguidos com falha ({erro})"
        disable(data, page, motivo, today)
        return motivo
    return None
