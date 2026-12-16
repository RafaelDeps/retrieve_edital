"""
Sinais de saúde compartilhados entre os fluxos ETL e o runner unificado.

Motivação: o runner tratava como `Sucesso` duas situações muito diferentes:

- o source devolveu **zero itens brutos** — o scraper quebrou;
- o source devolveu **zero itens novos** — o portal simplesmente não publicou nada.

Como as duas apareciam no log como "Sucesso, delta 0", as quedas da FINEP e do
CNPq passaram meses despercebidas. Ver `docs/spec_finep_cnpq_horizon.md`.

Os fluxos informam a contagem bruta pelo stdout, num formato que o runner
consegue ler sem acoplar-se ao código de cada fluxo.
"""

import logging
import re
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger(__name__)

FLOW_STATS_PREFIX = "[flow-stats]"

_FLOW_STATS_REGEX = re.compile(
    rf"{re.escape(FLOW_STATS_PREFIX)}\s+raw=(?P<raw>\d+)(?:\s+new=(?P<new>\d+))?"
    r"(?:\s+deferred=(?P<deferred>\d+))?"
    r"(?:\s+errors=(?P<errors>\d+)\s+error_types=(?P<error_types>\S+))?"
    r"(?:\s+created=(?P<created>\d+)\s+updated=(?P<updated>\d+)"
    r"\s+unchanged=(?P<unchanged>\d+)\s+closed=(?P<closed>\d+))?"
    r"(?:\s+closing_blocked=(?P<closing_blocked>1))?"
    r"(?:\s+network=(?P<network>\w+))?(?:\s+jina_pages=(?P<jina_pages>\d+))?"
    r"(?:\s+network_reason=(?P<network_reason>\S+))?"
    r"(?:\s+eligibility_pending=(?P<eligibility_pending>\d+))?"
    r"(?:\s+leitura_visual=(?P<visual_reads>\d+))?"
    r"(?:\s+fontes_falha=(?P<sources_failed>\S+))?"
    r"(?:\s+fontes_desativadas=(?P<sources_disabled>\S+))?"
    r"(?:\s+adiados_teto=(?P<deferred_by_cap>\d+))?"
)


@dataclass(frozen=True)
class FlowStats:
    """Contagens que um fluxo reporta ao runner."""

    raw_count: int
    new_count: Optional[int] = None
    # Itens não lidos porque a IA ficou indisponível (cota diária, chave);
    # voltam na próxima execução. Maior que zero vira Atenção no runner.
    deferred_count: int = 0
    # Itens cuja transformação lançou erro (spec 007): registrados como recusa
    # de validade curta; maior que zero vira Atenção no runner.
    errors: int = 0
    error_types: str = ""
    # Fontes que relêem tudo a cada execução (Horizon): o que mudou nos
    # arquivos e se o encerramento por ausência foi suspenso pela trava.
    created: Optional[int] = None
    updated: Optional[int] = None
    unchanged: Optional[int] = None
    closed: Optional[int] = None
    closing_blocked: bool = False
    # Acesso à origem quando ela recusa o GitHub (www.gov.br, spec 006): None é o
    # acesso direto; "jina" é o desvio (com o número de páginas); "failed" é a
    # falha de rede, com o motivo.
    network: Optional[str] = None
    # Itens publicados sem elegibilidade porque a leitura curta não aconteceu
    # (cota da IA, spec 011); completados depois. Maior que zero vira Atenção.
    eligibility_pending: int = 0
    jina_pages: int = 0
    network_reason: Optional[str] = None
    # Documentos sem texto lidos como imagem pela IA (spec 013). Só informativo.
    visual_reads: int = 0
    # Fontes da comunidade (spec 015): páginas com falha ("dom:rede,dom:vazia"),
    # domínios desativados nesta execução e links novos deixados para a próxima
    # por causa dos tetos. Qualquer um deles vira Atenção no runner.
    sources_failed: str = ""
    sources_disabled: str = ""
    deferred_by_cap: int = 0

    @property
    def source_returned_nothing(self) -> bool:
        """True quando o source não trouxe nenhum item bruto da origem."""
        return self.raw_count == 0


def emit_flow_stats(
    raw_count: int,
    new_count: Optional[int] = None,
    deferred_count: int = 0,
    errors: int = 0,
    error_types: Optional[str] = None,
    created: Optional[int] = None,
    updated: int = 0,
    unchanged: int = 0,
    closed: int = 0,
    closing_blocked: bool = False,
    network: Optional[str] = None,
    jina_pages: int = 0,
    network_reason: Optional[str] = None,
    eligibility_pending: int = 0,
    visual_reads: int = 0,
    sources_failed: str = "",
    sources_disabled: str = "",
    deferred_by_cap: int = 0,
    duplicates: int = 0,
    joined: int = 0,
    pending: int = 0,
    alerts: int = 0,
    cleanup: int = 0,
) -> None:
    """
    Publica as contagens do fluxo no stdout para o runner unificado ler.

    `raw_count` é o total lido da origem (antes de deduplicação); `new_count`,
    quando informado, é quanto sobrou depois de descartar o que já estava no
    registry.
    """
    line = f"{FLOW_STATS_PREFIX} raw={raw_count}"
    if new_count is not None:
        line += f" new={new_count}"
    if deferred_count > 0:
        line += f" deferred={deferred_count}"
    if errors > 0:
        line += f" errors={errors} error_types={error_types or 'desconhecido'}"
    if created is not None:
        line += f" created={created} updated={updated} unchanged={unchanged} closed={closed}"
    if closing_blocked:
        line += " closing_blocked=1"
    if network and network != "direct":
        line += f" network={network}"
        if network == "jina":
            line += f" jina_pages={jina_pages}"
        if network == "failed" and network_reason:
            line += f" network_reason={network_reason}"
    if eligibility_pending > 0:
        line += f" eligibility_pending={eligibility_pending}"
    if visual_reads > 0:
        line += f" leitura_visual={visual_reads}"
    # Campos da spec 015 sempre no fim, para não mexer na ordem lida pelo regex.
    if sources_failed:
        line += f" fontes_falha={sources_failed}"
    if sources_disabled:
        line += f" fontes_desativadas={sources_disabled}"
    if deferred_by_cap > 0:
        line += f" adiados_teto={deferred_by_cap}"
    # Spec 017: checagem contra o acervo nos fluxos da comunidade.
    if duplicates > 0:
        line += f" duplicatas={duplicates}"
    if joined > 0:
        line += f" alteracoes_juntadas={joined}"
    if pending > 0:
        line += f" alteracoes_pendentes={pending}"
    # Spec 018: issues de aviso de fonte desativada abertas nesta execução.
    if alerts > 0:
        line += f" avisos_desativacao={alerts}"
    # Spec 019: correções da limpeza de identidade nas fontes próprias.
    if cleanup > 0:
        line += f" limpeza={cleanup}"
    print(line, flush=True)


def network_stats(source) -> dict:
    """
    Estado de rede de uma fonte com `fetcher` (www.gov.br, spec 006), pronto para
    `emit_flow_stats(**...)`. Acesso direto não gera campo nenhum.
    """
    fetcher = getattr(source, "fetcher", None)
    mode = getattr(fetcher, "mode", "direct")
    if fetcher is None or mode == "direct":
        return {}
    stats = {"network": mode, "jina_pages": getattr(fetcher, "jina_pages", 0)}
    if mode == "failed":
        stats["network_reason"] = getattr(fetcher, "failure_reason", None)
    return stats


def parse_flow_stats(output: str) -> Optional[FlowStats]:
    """
    Extrai as contagens da saída de um fluxo.

    Retorna `None` quando o fluxo não publicou estatísticas — fluxos ainda não
    instrumentados continuam funcionando, apenas sem esse sinal.
    """
    if not output:
        return None
    match = None
    for match in _FLOW_STATS_REGEX.finditer(output):
        pass  # a última ocorrência é a que vale
    if match is None:
        return None
    fields = match.groupdict()

    def number(name, default=None):
        return int(fields[name]) if fields[name] is not None else default

    changes = {}
    if fields["created"] is not None:
        changes = {name: number(name) for name in ("created", "updated", "unchanged", "closed")}
    return FlowStats(
        raw_count=number("raw"),
        new_count=number("new"),
        deferred_count=number("deferred", 0),
        errors=number("errors", 0),
        error_types=fields["error_types"] or "",
        closing_blocked=fields["closing_blocked"] is not None,
        network=fields["network"],
        jina_pages=number("jina_pages", 0),
        network_reason=fields["network_reason"],
        eligibility_pending=number("eligibility_pending", 0),
        visual_reads=number("visual_reads", 0),
        sources_failed=fields["sources_failed"] or "",
        sources_disabled=fields["sources_disabled"] or "",
        deferred_by_cap=number("deferred_by_cap", 0),
        **changes,
    )


def warn_on_redirect(requested_url: str, final_url: str) -> bool:
    """
    Avisa quando a URL de listagem redirecionou para outro domínio ou caminho.

    Foi exatamente esse o sintoma da queda da FINEP: a URL antiga passou a
    responder 301 para um portal novo e o parser seguiu rodando contra uma
    página sem editais. Retorna True quando houve redirecionamento relevante.
    """
    if not requested_url or not final_url:
        return False
    if _canonical(requested_url) == _canonical(final_url):
        return False
    logger.warning(
        "URL de listagem redirecionou: %s -> %s. "
        "Se o parser depender da estrutura antiga, ele pode estar extraindo zero itens.",
        requested_url,
        final_url,
    )
    return True


def _canonical(url: str) -> str:
    """Normaliza esquema, 'www.' e barra final para comparar apenas domínio + caminho."""
    without_scheme = re.sub(r"^https?://", "", url.strip(), flags=re.IGNORECASE)
    without_www = re.sub(r"^www\.", "", without_scheme, flags=re.IGNORECASE)
    return without_www.rstrip("/").lower()
