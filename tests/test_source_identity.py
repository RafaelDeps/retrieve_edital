"""Identidade do edital dentro de uma fonte própria e plano de limpeza (spec 019)."""

import json
import shutil
from pathlib import Path

import pytest

from src.components.transforms.source_identity import (
    ACTION_CLOSE,
    SavedFile,
    choose_keeper,
    identity,
    is_cancelled_code,
    link_identity,
    plan_cleanup,
)

ACERVO = Path(__file__).resolve().parent / "fixtures" / "identidade_fontes" / "acervo"
TOPIC = "https://ec.europa.eu/info/funding-tenders/opportunities/portal/screen/opportunities/topic-details/"


@pytest.mark.parametrize("url, expected", [
    ("https://fapes.es.gov.br/media/Editais/edital.pdf?v=1794337738426", "https://fapes.es.gov.br/media/Editais/edital.pdf"),
    ("https://x.br/doc?id=3&v=9", "https://x.br/doc?id=3"),
    ("https://x.br/doc?id=3", "https://x.br/doc?id=3"),
    ("https://x.br/doc.pdf", "https://x.br/doc.pdf"),
])
def test_link_identity(url, expected):
    assert link_identity(url) == expected


def test_cancelled_code():
    assert is_cancelled_code("HORIZON-NEB-2027-01-REGEN-03-CANCELLED")
    assert not is_cancelled_code("HORIZON-NEB-2027-01-REGEN-03")


def horizon(code, nome="T", prazo="2026-10-28"):
    return {"link": TOPIC + code, "nome": nome, "data_encerramento": prazo}


def test_horizon_renamed_is_the_same():
    assert identity("horizon", horizon("HORIZON-EIC-PATHFINDERCHALLENGES-01-01")) == identity(
        "horizon", horizon("HORIZON-EIC-2026-PATHFINDERCHALLENGES-01-01"))


@pytest.mark.parametrize("a, b", [
    (horizon("HORIZON-CID-2026-01-02", prazo="2026-09-15"), horizon("HORIZON-CID-2027-01-02", prazo="2027-09-15")),
    (horizon("HORIZON-CL4-2027-SPACE-03-83", prazo="2027-09-02"), horizon("HORIZON-CL4-2027-SPACE-07-83", prazo="2027-09-02")),
    (horizon("HORIZON-WIDERA-2026-05-WIDENING-01", prazo="2026-09-09"), horizon("HORIZON-WIDERA-2027-03-WIDENING-01", prazo="2027-09-08")),
])
def test_horizon_editions_and_calls_are_different(a, b):
    assert identity("horizon", a) != identity("horizon", b)


def test_other_sources_have_no_rule():
    assert identity("cnpq", {"link": "x"}) is None


def saved_of(fonte_key, base=ACERVO):
    found = []
    for directory in ("output", "arquivo"):
        for path in sorted((base / directory).glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("fonte_key") == fonte_key:
                found.append(SavedFile(str(path), data, directory == "arquivo"))
    return found


def test_plan_on_the_real_collection():
    fapes = plan_cleanup(saved_of("fapes"), "fapes")
    horizon_plan = plan_cleanup(saved_of("horizon"), "horizon")
    finep = plan_cleanup(saved_of("finep"), "finep")
    assert len(fapes) == 3 and all(len(c.removidos) == 1 for c in fapes)
    merges = [c for c in horizon_plan if c.acao != ACTION_CLOSE]
    closes = [c for c in horizon_plan if c.acao == ACTION_CLOSE]
    assert len(merges) == 3 and len(closes) == 1 and closes[0].caminho.endswith("_701cc2.json")
    assert all("-2026-" in c.mantido.dados["link"] for c in merges)
    assert len(finep) == 1 and finep[0].mantido.dados["link"].endswith("/721681")
    touched = {Path(c.mantido.caminho).stem for c in merges} | {Path(r.caminho).stem for c in merges for r in c.removidos}
    assert not any(name.startswith(("era_fellowships", "ri_in_support", "space_critical")) for name in touched)


def test_keeper_prefers_the_one_with_more_attachments():
    a = SavedFile("a_0ac6c7.json", {"anexos": [1, 2, 3], "cronograma": []})
    b = SavedFile("a.json", {"anexos": [], "cronograma": []})
    assert choose_keeper([a, b], "fapes") is a


def test_second_plan_after_cleanup_is_empty(tmp_path):
    shutil.copytree(ACERVO, tmp_path / "acervo")
    base = tmp_path / "acervo"
    for c in plan_cleanup(saved_of("fapes", base), "fapes"):
        target = c.regravar_em or c.mantido.caminho
        Path(target).write_text(json.dumps(c.mantido.dados, ensure_ascii=False), encoding="utf-8")
        for path in [r.caminho for r in c.removidos] + ([c.mantido.caminho] if c.regravar_em else []):
            if path != target:
                Path(path).unlink(missing_ok=True)
    assert plan_cleanup(saved_of("fapes", base), "fapes") == []
