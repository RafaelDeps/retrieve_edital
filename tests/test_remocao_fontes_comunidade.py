"""A fonte genérica da spec 015 saiu do projeto (spec 022, FR-026 e SC-010)."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REMOVED_FILES = (
    "src/components/sources/fontes_comunidade_source.py",
    "src/community_sources_store.py",
    "src/flows/ingest_fontes_comunidade_flow.py",
    "src/flows/source_suggestions.py",
    "registry/fontes_comunidade.json",
    "docs/fontes_comunidade.md",
)
OLD_NAMES = re.compile(
    r"community_sources_store|FontesComunidadeSource|fontes_comunidade_source|ingest_fontes_comunidade_flow"
    r"|FONTES_COMUNIDADE|source_suggestions\b"
)
THIS_FILE = Path(__file__).name


def test_the_generic_reader_the_store_and_the_flow_do_not_exist():
    assert [f for f in REMOVED_FILES if (ROOT / f).exists()] == []


def test_nothing_in_the_code_the_tests_or_the_workflows_refers_to_them():
    offenders = []
    for folder in ("src", "scripts", "tests", ".github"):
        for path in (ROOT / folder).rglob("*"):
            if not path.is_file() or path.suffix not in (".py", ".yml", ".feature", ".md") or path.name == THIS_FILE:
                continue
            if OLD_NAMES.search(path.read_text(encoding="utf-8", errors="ignore")):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == []


def test_the_environment_example_has_the_new_variables_only():
    text = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "FONTES_COMUNIDADE_" not in text
    for name in ("INDICADAS_TENTATIVAS_DIA", "INDICADAS_MAX_PRS_ABERTOS", "INDICADAS_MAX_PRS_SEMANA", "INDICADAS_DIAS_SEM_LEITURA"):
        assert name in text


def test_the_indication_flow_still_exists():
    from src.flows import ingest_comunidade_flow

    assert callable(ingest_comunidade_flow.run_pipeline) and callable(ingest_comunidade_flow.promote_published)
