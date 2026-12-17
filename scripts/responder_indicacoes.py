"""Passo "Responder" do job `gerar-fontes` (spec 022): comenta, rotula e fecha as issues do portal."""

import logging
import os
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from src import indicadas_store as store  # noqa: E402
from src.components.sources.github_issues import IndicacoesClient  # noqa: E402
from src.indicadas import replies  # noqa: E402

logger = logging.getLogger("responder_indicacoes")


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    path = os.getenv("INDICADAS_REGISTRO", store.DEFAULT_PATH)
    try:
        data = store.load(path)
    except store.IndicadasStoreError as exc:
        logger.error("Respostas das indicações: %s. O registro não foi regravado.", exc)
        return 1
    sent = replies.send_all(data, IndicacoesClient(), date.today())
    if sent:
        store.save(data, path)
    logger.info("Respostas enviadas às indicações: %s.", sent)
    return 0


if __name__ == "__main__":
    sys.exit(main())
