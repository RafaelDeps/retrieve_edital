"""Teste de contrato do scraper indicado `ufmg_prpq_editais` (spec 022). Gerado por molde, não escrito pela IA."""

import json
from pathlib import Path

from src.indicadas import sandbox, static_check

ROOT = Path(__file__).resolve().parents[2]
KEY = "ufmg_prpq_editais"
DOMINIO = "www.ufmg.br"
SCRAPER = ROOT / "src" / "components" / "sources" / "indicadas" / f"{KEY}.py"
FIXTURE = ROOT / "tests" / "fixtures" / "indicadas" / KEY
PAGINA = "https://www.ufmg.br/prpq/editais/"


def _html():
    return (FIXTURE / "pagina.html").read_text(encoding="utf-8")


def test_passes_the_static_check():
    result = static_check.check(SCRAPER.read_text(encoding="utf-8"), DOMINIO, expected_key=KEY)
    assert result.ok, result.reason


def test_links_of_the_saved_page_are_valid_and_stable():
    result = sandbox.run_function(str(SCRAPER), "extrair_links", _html(), PAGINA)
    assert result.ok, result.erro
    links = result.resultado
    assert links, "a página salva precisa ter pelo menos 1 link"
    urls = [link["url"] for link in links]
    assert len(urls) == len(set(urls)), "links repetidos"
    expected = json.loads((FIXTURE / "links_esperados.json").read_text(encoding="utf-8"))
    assert links == expected


def test_next_page_is_none_or_an_absolute_url():
    result = sandbox.run_function(str(SCRAPER), "proxima_pagina", _html(), PAGINA)
    if not result.ok and "falta a função" in result.erro:
        return  # a função é opcional
    assert result.ok, result.erro
    assert result.resultado is None or result.resultado.startswith(("http://", "https://"))
