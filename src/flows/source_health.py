"""
Saúde das fontes indicadas visível fora do log (specs 018 e 022).

- `alert_disabled_sources`: uma issue no fork do coletor para cada fonte desativada ainda sem aviso; o dia do
  aviso fica no registro (`aviso_desativacao_em`), então cada desativação gera um aviso só. Falha no envio
  vai para o log e é tentada de novo na execução seguinte.
- `sources_summary` / `publish_summary`: tabelas das fontes e dos pedidos no resumo da execução do GitHub
  Actions (`GITHUB_STEP_SUMMARY`) e no log.
"""

import json
import logging
import os
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Dict, Iterable

from src import indicadas_store as store

logger = logging.getLogger(__name__)

ALERT_LABEL = "fonte-desativada"
ALERT_TITLE = "Fonte indicada desativada: {dominio}"
SUMMARY_ENV = "GITHUB_STEP_SUMMARY"
SUMMARY_TITLE = "### Fontes indicadas"
REQUESTS_TITLE = "### Pedidos de geração"
EMPTY_SUMMARY = "Nenhuma fonte indicada aprovada."
EMPTY_REQUESTS = "Nenhum pedido de geração."


def alert_body(entry: Dict) -> str:
    correction = entry.get("pedido_correcao")
    return "\n".join([
        "Uma fonte indicada foi desativada pela leitura diária.",
        "",
        f"- **Instituição:** {entry.get('instituicao') or store.domain_of(entry['pagina'])}",
        f"- **Página:** {entry.get('pagina')}",
        f"- **Motivo:** {entry.get('motivo_desativacao') or 'sem motivo registrado'}",
        f"- **Último erro:** {entry.get('ultimo_erro') or '—'}",
        f"- **Dias seguidos sem leitura:** {entry.get('dias_sem_leitura') or 0}",
        f"- **Última leitura com edital:** {entry.get('ultima_leitura_em') or 'nunca'}",
        f"- **Desativada em:** {entry.get('desativada_em')}",
        f"- **Pedido de correção:** {correction or 'ainda não aberto'}",
        "",
        "**Como reativar:** o coletor gera uma versão nova do scraper e abre um PR de correção; a fonte volta "
        "a ser lida depois que o PR for aprovado.",
    ])


def alert_disabled_sources(fontes: Dict, client, today: date) -> int:
    """Abre os avisos pendentes (um por desativação); devolve quantos foram abertos."""
    due = [
        entry for entry in fontes.values()
        if entry.get("estado") == store.FONTE_DESATIVADA and entry.get("desativada_em")
        and not entry.get("aviso_desativacao_em")
    ]
    if not due:
        return 0
    if client is None or not getattr(client, "can_write", False):
        logger.error("Aviso de fonte desativada não enviado (sem GITHUB_TOKEN): %s fonte(s).", len(due))
        return 0
    sent = 0
    for entry in due:
        title = ALERT_TITLE.format(dominio=store.domain_of(entry["pagina"]))
        try:
            number = client.create_issue(title, alert_body(entry), [ALERT_LABEL])
        except Exception as exc:
            logger.error("Aviso de fonte desativada não enviado (%s): %s", exc, entry.get("pagina"))
            continue
        entry["aviso_desativacao_em"] = today.isoformat()
        logger.warning("Aviso de fonte desativada aberto (#%s): %s", number, entry.get("pagina"))
        sent += 1
    return sent


def _published_per_page(dirs: Iterable[str]) -> Counter:
    counts: Counter = Counter()
    for directory in dirs:
        base = Path(directory)
        if not base.is_dir():
            continue
        for path in base.glob("*.json"):
            try:
                origin = (json.loads(path.read_text(encoding="utf-8")) or {}).get("fonte_comunidade") or {}
            except (OSError, ValueError, AttributeError):
                continue
            page = origin.get("pagina_editais") if isinstance(origin, dict) else None
            if page:
                counts[store.page_identity(page)] += 1
    return counts


def _state(entry: Dict) -> str:
    state = entry.get("estado") or ""
    detail = entry.get("motivo_desativacao") or ""
    return f"{state} ({detail})" if detail and state != store.FONTE_ATIVA else state


def sources_summary(registry: Dict, output_dir: str, archive_dir: str) -> str:
    """Tabelas Markdown das fontes (uma linha por fonte) e dos pedidos (uma linha por pedido em andamento)."""
    fontes, pedidos = registry.get("fontes") or {}, registry.get("pedidos") or {}
    lines = [SUMMARY_TITLE, ""]
    if not fontes:
        lines += [EMPTY_SUMMARY, ""]
    else:
        counts = _published_per_page(dirs=(output_dir, archive_dir))
        lines += [
            "| Instituição | Página | Estado | Última leitura | Dias sem leitura | Editais |",
            "| :-- | :-- | :-- | :-- | --: | --: |",
        ]
        for entry in sorted(fontes.values(), key=lambda e: (e.get("estado") != store.FONTE_ATIVA, e.get("pagina", ""))):
            lines.append(
                f"| {entry.get('instituicao') or store.domain_of(entry.get('pagina', ''))} | {entry.get('pagina')} | "
                f"{_state(entry)} | {entry.get('ultima_leitura_em') or '—'} | {int(entry.get('dias_sem_leitura') or 0)} | "
                f"{counts.get(store.page_identity(entry.get('pagina', '')), 0)} |"
            )
        lines.append("")
    lines += [REQUESTS_TITLE, ""]
    open_states = (store.PENDENTE, store.GERANDO, store.PR_ABERTO)
    waiting = [p for p in pedidos.values() if p["estado"] in open_states]
    totals = Counter(p["estado"] for p in pedidos.values())
    if not waiting:
        lines.append(EMPTY_REQUESTS)
    else:
        lines += ["| Pedido | Tipo | Página | Estado | Motivo | PR |", "| :-- | :-- | :-- | :-- | :-- | --: |"]
        for pedido in sorted(waiting, key=lambda p: (p["criado_em"], p["id"])):
            lines.append(
                f"| {pedido['id']} | {pedido['tipo']} | {pedido['pagina']} | {pedido['estado']} | "
                f"{pedido.get('motivo') or '—'} | {('#' + str(pedido['pr'])) if pedido.get('pr') else '—'} |"
            )
    if totals:
        lines += ["", "Total por estado: " + ", ".join(f"{state} {count}" for state, count in sorted(totals.items()))]
    return "\n".join(lines) + "\n"


def publish_summary(text: str, environ=os.environ) -> None:
    """No resumo da execução do GitHub Actions, quando existe; sempre no log."""
    logger.info("Resumo das fontes indicadas:\n%s", text)
    path = environ.get(SUMMARY_ENV)
    if not path:
        return
    try:
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(text + "\n")
    except OSError as exc:
        logger.error("Resumo das fontes não gravado em %s: %s", SUMMARY_ENV, exc)
