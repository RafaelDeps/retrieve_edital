"""
Sincroniza o registro com o que está no código e no GitHub (spec 022, research.md R12).

- scraper novo em `indicadas/` sem entrada em `fontes` = o PR foi aprovado: cria a fonte ativa e marca o
  pedido `aprovado`;
- scraper de fonte desativada com `hash` diferente = a correção foi aprovada: reativa a fonte;
- PR de geração fechado sem merge (e sem o arquivo) = `fechado_sem_merge`;
- fonte cujo arquivo sumiu = desativada.
"""

import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List

from src import indicadas_store as store
from src.indicadas.discovery import Discovery

logger = logging.getLogger(__name__)

MOTIVO_ARQUIVO_REMOVIDO = "arquivo do scraper removido"


@dataclass
class SyncResult:
    approved: List[str] = field(default_factory=list)
    reactivated: List[str] = field(default_factory=list)
    closed_without_merge: List[str] = field(default_factory=list)
    removed: List[str] = field(default_factory=list)


def _approve_requests(data: Dict[str, Any], key: str, today: date) -> None:
    for pedido in data["pedidos"].values():
        if pedido.get("fonte_key") == key and pedido["estado"] == store.PR_ABERTO:
            store.transition(data, pedido["id"], store.APROVADO, today, "")


def sync(data: Dict[str, Any], found: Discovery, today: date, pr_client: Any = None) -> SyncResult:
    result = SyncResult()
    files = {scraper.fonte_key: scraper for scraper in found.scrapers}
    for key, scraper in files.items():
        fonte = data["fontes"].get(key)
        if fonte is None:
            fonte = store.add_fonte(data, key, scraper.pagina, scraper.hash, today)
            fonte["instituicao"] = next(
                (p["instituicao"] for p in data["pedidos"].values() if p.get("fonte_key") == key and p.get("instituicao")),
                scraper.orgao,
            )
            _approve_requests(data, key, today)
            result.approved.append(key)
            logger.info("Scraper aprovado: %s (%s).", key, scraper.pagina)
        elif fonte["codigo_hash"] != scraper.hash:
            if fonte["estado"] == store.FONTE_DESATIVADA:
                store.reactivate(data, key, scraper.hash, today)
                _approve_requests(data, key, today)
                result.reactivated.append(key)
                logger.info("Correção aprovada: %s volta a ser lida.", key)
            else:
                fonte["codigo_hash"] = scraper.hash
        fonte["pagina"] = scraper.pagina
    for key, fonte in data["fontes"].items():
        if key not in files and fonte["estado"] == store.FONTE_ATIVA:
            store.disable(data, key, MOTIVO_ARQUIVO_REMOVIDO, today)
            result.removed.append(key)
            logger.warning("Fonte %s desativada: %s.", key, MOTIVO_ARQUIVO_REMOVIDO)
    if pr_client is not None:
        _close_without_merge(data, files, today, pr_client, result)
    return result


def _close_without_merge(data, files, today, pr_client, result) -> None:
    for pedido in list(data["pedidos"].values()):
        if pedido["estado"] != store.PR_ABERTO or not pedido.get("pr"):
            continue
        try:
            state, merged = pr_client.state(pedido["pr"])
        except Exception as exc:
            logger.warning("Estado do PR #%s não lido (%s); tentado de novo amanhã.", pedido["pr"], type(exc).__name__)
            continue
        if state == "closed" and not merged:
            store.transition(data, pedido["id"], store.FECHADO_SEM_MERGE, today, "")
            result.closed_without_merge.append(pedido["id"])
            logger.info("PR #%s fechado sem merge (pedido %s).", pedido["pr"], pedido["id"])
