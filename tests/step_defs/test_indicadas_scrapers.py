"""Passos compartilhados dos cenários BDD de cada scraper indicado (spec 022): um .feature por scraper."""

import json
from pathlib import Path

from pytest_bdd import given, parsers, scenarios, then, when

from src.indicadas import sandbox

ROOT = Path(__file__).resolve().parents[2]
FEATURES = ROOT / "docs" / "features" / "indicadas"
# Sem scraper aprovado ainda não há cenário: o pytest-bdd recusa uma pasta sem .feature.
if any(FEATURES.glob("*.feature")):
    scenarios("../../docs/features/indicadas")


@given(parsers.parse('the saved page of the indicated source "{key}"'), target_fixture="source")
def _saved_page(key):
    folder = ROOT / "tests" / "fixtures" / "indicadas" / key
    scraper = ROOT / "src" / "components" / "sources" / "indicadas" / f"{key}.py"
    text = scraper.read_text(encoding="utf-8")
    pagina = next(line.split('"')[1] for line in text.splitlines() if line.startswith("PAGINA = "))
    return {"key": key, "folder": folder, "scraper": scraper, "pagina": pagina}


@when("the scraper reads the page in the sandbox", target_fixture="reading")
def _read(source):
    html = (source["folder"] / "pagina.html").read_text(encoding="utf-8")
    return sandbox.run_function(str(source["scraper"]), "extrair_links", html, source["pagina"])


@then("the links are the expected ones")
def _expected(source, reading):
    assert reading.ok, reading.erro
    expected = json.loads((source["folder"] / "links_esperados.json").read_text(encoding="utf-8"))
    assert reading.resultado == expected and expected
