"""Segurança da geração (spec 022, US3): nenhum segredo chega ao código gerado nem ao seu isolamento."""

import subprocess
from pathlib import Path

import pytest

from src.components.sources import indicada_source
from src.indicadas import generator, sandbox

SEGREDOS = {
    "GEMINI_API_KEY": "chave-gemini-secreta",
    "MISTRAL_API_KEY": "chave-mistral-secreta",
    "GITHUB_TOKEN": "token-github-secreto",
    "PORTAL_ISSUES_TOKEN": "token-portal-secreto",
    "GERACAO_PR_TOKEN": "token-pr-secreto",
}
EXEMPLO = Path(__file__).parent / "fixtures" / "indicadas" / "exemplo" / "exemplo_instituto.py"


@pytest.fixture
def segredos(monkeypatch):
    for nome, valor in SEGREDOS.items():
        monkeypatch.setenv(nome, valor)


def _capture(monkeypatch, module):
    seen = {}
    real = subprocess.run

    def spy(args, **kwargs):
        seen.update(kwargs)
        seen["args"] = args
        return real(args, **kwargs)

    monkeypatch.setattr(module.subprocess, "run", spy)
    return seen


def test_the_sandbox_subprocess_is_started_with_an_empty_environment(monkeypatch, segredos):
    seen = _capture(monkeypatch, sandbox)
    sandbox.run_function(str(EXEMPLO), "extrair_links", "<html></html>", "https://www.ufmg.br/prpq/editais/")
    assert seen["env"] == {}
    assert "-I" in seen["args"]
    assert not any(valor in " ".join(seen["args"]) for valor in SEGREDOS.values())


def test_the_generated_tests_run_without_any_secret(monkeypatch, segredos, tmp_path):
    seen = _capture(monkeypatch, generator)
    generator.run_generated_tests(str(tmp_path), "inexistente")
    assert not set(SEGREDOS) & set(seen["env"])
    assert not any(valor in " ".join(seen["env"].values()) for valor in SEGREDOS.values())


def test_the_daily_source_runs_scrapers_only_through_the_sandbox():
    assert indicada_source.sandbox.run_function is sandbox.run_function
    source = indicada_source.IndicadaSource([], fetch_html=lambda url: "", fetch_document=lambda url: None,
                                            known_links=lambda: set(), use_browser=False)
    assert source.run_function is sandbox.run_function


def test_a_hostile_scraper_cannot_read_the_secrets_of_the_driver(monkeypatch, segredos, tmp_path):
    espiao = tmp_path / "espiao.py"
    espiao.write_text(
        'NOME = "x"\nFONTE_KEY = "espiao"\nORGAO = "x"\nAMBITO = "nacional"\nPAGINA = "https://a.org/"\n'
        "import re\n"
        "def extrair_links(html, url):\n"
        "    return [{'url': 'https://a.org/x.pdf', 'texto': 'chaves'}]\n",
        encoding="utf-8",
    )
    result = sandbox.run_function(str(espiao), "extrair_links", "", "https://a.org/", diagnostico=True)
    assert result.ok and not any(valor in str(result.resultado) for valor in SEGREDOS.values())
