"""Registro central uma vez só (spec 022, SC-005): gerar um scraper não edita nenhum arquivo central."""

from pathlib import Path

from scripts import run_all_flows
from src import processed_store
from src.indicadas import generator, pull_requests as prs

ROOT = Path(__file__).resolve().parents[1]


def test_the_index_has_one_key_for_all_indicated_scrapers():
    assert "indicadas" in processed_store.SOURCES
    assert "fontes_comunidade" not in processed_store.SOURCES


def test_the_runner_reads_the_indicated_scrapers_right_after_the_community_flow():
    names = [name for name, _ in run_all_flows.FLOW_COMMANDS]
    assert names.index("INDICADAS") == names.index("COMUNIDADE") + 1
    assert run_all_flows.REGISTRY_KEYS["INDICADAS"] == "indicadas"
    assert "indicadas" in run_all_flows.EMPTY_SOURCE_IS_NORMAL


def test_a_pull_request_only_touches_the_scraper_folder_the_fixtures_the_test_the_scenario_and_the_report(tmp_path):
    key = "qualquer_site"
    for relative in (
        generator.SCRAPER_PATH.format(key=key), f"{generator.FIXTURE_DIR.format(key=key)}/pagina.html",
        f"{generator.FIXTURE_DIR.format(key=key)}/links_esperados.json", generator.TEST_PATH.format(key=key),
        generator.FEATURE_PATH.format(key=key), generator.REPORT_PATH.format(key=key),
        "src/flows/ingest_indicadas_flow.py", "scripts/run_all_flows.py",
    ):
        target = tmp_path / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("x", encoding="utf-8")
    files = prs.files_of(str(tmp_path), key)
    assert len(files) == 6
    assert all(
        f.startswith(("src/components/sources/indicadas/", "tests/fixtures/indicadas/", "tests/indicadas/",
                      "docs/features/indicadas/", "docs/indicadas/"))
        for f in files
    )


def test_no_central_file_names_a_specific_scraper():
    central = [ROOT / "src/processed_store.py", ROOT / "scripts/run_all_flows.py",
               ROOT / "src/components/transforms/publication_rules.py",
               ROOT / "src/components/transforms/edital_identity.py", ROOT / "src/indicadas_store.py"]
    scrapers = sorted((ROOT / "src/components/sources/indicadas").glob("*.py"))
    for scraper in scrapers:
        if scraper.name == "__init__.py":
            continue
        assert not any(scraper.stem in path.read_text(encoding="utf-8") for path in central), scraper.name
