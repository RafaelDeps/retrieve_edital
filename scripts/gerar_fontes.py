"""
Passo "Gerar" do job `gerar-fontes` (spec 022): gera o scraper de cada pedido pendente.

    python scripts/gerar_fontes.py                      # execução do CI
    python scripts/gerar_fontes.py --verificar ARQUIVO  # só a verificação estática de um scraper
    python scripts/gerar_fontes.py --simular --pagina HTML --saida PASTA  # ensaio com IA simulada

O código gerado só roda no isolamento (`src.indicadas.sandbox`), nunca neste processo.
"""

import argparse
import logging
import os
import re
import sys
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from src import indicadas_store as store  # noqa: E402
from src.indicadas import generation_run, generator, static_check  # noqa: E402

logger = logging.getLogger("gerar_fontes")
DEFAULT_WORK_DIR = "work"
SIMULATED_PAGE = "https://www.ufmg.br/prpq/editais/"


def verify(path: str) -> int:
    text = open(path, encoding="utf-8").read()
    found = re.search(r'^PAGINA\s*=\s*["\']([^"\']+)', text, re.MULTILINE)
    domain = found.group(1).split("/")[2] if found and found.group(1).count("/") >= 2 else ""
    result = static_check.check(text, domain, expected_key=os.path.splitext(os.path.basename(path))[0])
    if result.ok:
        print("ok: passa na verificação estática")
        return 0
    print(f"barrado pela verificação estática: {result.reason}")
    return 1


class _ReferenceAI:
    """IA do ensaio: devolve o scraper de referência do repositório, sem chamar nenhum provedor."""

    def __init__(self, code: str):
        self.code = code

    def generate_text(self, prompt: str, system: str = "") -> str:
        return f"```python\n{self.code}\n```"


def simulate(page_file: str, out_dir: str) -> int:
    example = open(os.path.join(ROOT, generator.EXAMPLE_PATH), encoding="utf-8").read()
    html = open(page_file, encoding="utf-8").read()
    request = generator.GenerationRequest("ensaio", "Ensaio", SIMULATED_PAGE)
    result = generator.attempt(_ReferenceAI(example), request, html, out_dir, example_code=example, today=date.today())
    if not result.ok:
        print(f"falhou: {result.falha}")
        return 1
    print(f"ok: {len(result.links)} links; arquivos em {out_dir}")
    return 0


def run_ci() -> int:
    from src.components.sources.edital_page_reader import fetch_link
    from src.components.sources.govbr_fetcher import GovBrFetcher
    from src.components.sources.listing_fetcher import ListingFetcher, render_with_browser
    from src.components.transforms.extraction_service import get_extraction_service
    from src.indicadas.pull_requests import PullRequestsClient

    today = date.today()
    govbr = GovBrFetcher(source_name="Geração de fontes")
    client = PullRequestsClient(token=os.getenv("GITHUB_TOKEN", ""))
    try:
        summary = generation_run.run(
            os.getenv("INDICADAS_REGISTRO", store.DEFAULT_PATH), ROOT, os.getenv("INDICADAS_TRABALHO", DEFAULT_WORK_DIR),
            today, get_extraction_service(), ListingFetcher("Geração de fontes"), client,
            lambda url: fetch_link(url, govbr), render_html=render_with_browser,
        )
    except store.IndicadasStoreError as exc:
        logger.error("Geração de fontes: %s. O registro não foi regravado.", exc)
        return 1
    logger.info(
        "Geração de fontes: %s processados, %s gerados, %s falhos, %s pendentes, PRs abertos %s, PRs da semana %s.",
        summary.processed, summary.generated, summary.failed, len(summary.pending), summary.open_prs, summary.week_prs,
    )
    for pedido, reason in summary.pending.items():
        logger.info("Pedido %s pendente: %s", pedido, reason)
    return 0


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--verificar", metavar="ARQUIVO")
    parser.add_argument("--simular", action="store_true")
    parser.add_argument("--pagina", metavar="HTML")
    parser.add_argument("--saida", metavar="PASTA")
    args = parser.parse_args(argv)
    if args.verificar:
        return verify(args.verificar)
    if args.simular:
        if not args.pagina or not args.saida:
            parser.error("--simular precisa de --pagina e --saida")
        return simulate(args.pagina, args.saida)
    return run_ci()


if __name__ == "__main__":
    sys.exit(main())
