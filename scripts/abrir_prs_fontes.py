"""Passo "Abrir PRs" do job `gerar-fontes` (spec 022): só código confiável, com o token de PR."""

import logging
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import indicadas_store as store  # noqa: E402
from src.indicadas import publish  # noqa: E402
from src.indicadas.pull_requests import PullRequestsClient  # noqa: E402

logger = logging.getLogger("abrir_prs_fontes")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    token = (os.getenv("GERACAO_PR_TOKEN") or os.getenv("GITHUB_TOKEN") or "").strip()
    if not os.getenv("GERACAO_PR_TOKEN"):
        logger.warning("GERACAO_PR_TOKEN ausente: o PR abre com o token do workflow e o CI do PR não roda sozinho.")
    try:
        opened = publish.open_pull_requests(
            os.getenv("INDICADAS_REGISTRO", store.DEFAULT_PATH), ROOT, os.getenv("INDICADAS_TRABALHO", "work"),
            date.today(), PullRequestsClient(token=token), os.getenv("INDICADAS_PR_BASE") or os.getenv("GITHUB_REF_NAME", "main"), token=token,
        )
    except store.IndicadasStoreError as exc:
        logger.error("PRs de fontes: %s. O registro não foi regravado.", exc)
        return 1
    logger.info("PRs de fontes abertos: %s.", opened)
    return 0


if __name__ == "__main__":
    sys.exit(main())
