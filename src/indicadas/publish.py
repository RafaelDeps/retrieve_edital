"""
Passo "Abrir PRs" do job `gerar-fontes` (spec 022, contracts/geracao_ci.md).

Lê o `resultado.json` do passo de geração, abre um PR por scraper gerado e grava o número no registro
(`gerando` → `pr_aberto`). Só código confiável, com o token de PR; nunca executa o código gerado. Falha de
um PR não impede os outros: o pedido continua `gerando` e volta para a fila no dia seguinte.
"""

import json
import logging
import os
from datetime import date
from typing import Any, Callable, Optional

from src import indicadas_store as store
from src.indicadas import generation_run, pull_requests as prs

logger = logging.getLogger(__name__)


def open_pull_requests(
    registry_path: str,
    repo_root: str,
    work_dir: str,
    today: date,
    client: prs.PullRequestsClient,
    base: str,
    token: str = "",
    prepare: Callable[..., str] = prs.prepare_branch,
) -> int:
    """Abre os PRs dos itens bem-sucedidos; devolve quantos abriu."""
    path = os.path.join(work_dir, generation_run.RESULT_FILE)
    if not os.path.isfile(path):
        return 0
    with open(path, encoding="utf-8") as handle:
        results = json.load(handle)
    data = store.load(registry_path)
    opened = 0
    for item in results:
        if not item.get("ok"):
            continue
        pedido = data["pedidos"].get(item["pedido"])
        if pedido is None or pedido["estado"] != store.GERANDO:
            continue
        try:
            branch = prepare(repo_root, item["staging"], item["fonte_key"], item["nome"], version=item["versao"], token=token, base=base)
            title = (f"Fonte indicada: {item['nome']}" if item["tipo"] == store.TIPO_NOVA
                     else f"Correção da fonte indicada: {item['nome']}")
            body = prs.pr_body(item["nome"], item["fonte_key"], item["pagina"], item["origem"], item["relatorio"])
            number = client.create(branch, base, title, body)
        except Exception as exc:
            logger.error("PR do pedido %s não aberto (%s): %s", item["pedido"], type(exc).__name__, exc)
            continue
        pedido["pr"] = number
        pedido["pr_url"] = f"https://github.com/{client.repo}/pull/{number}"
        store.transition(data, pedido["id"], store.PR_ABERTO, today, "")
        opened += 1
        logger.info("PR #%s aberto para %s (%s).", number, item["fonte_key"], branch)
        store.save(data, registry_path)  # um PR aberto nunca fica sem registro, mesmo se o próximo falhar
    return opened
