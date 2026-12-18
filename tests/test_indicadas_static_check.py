"""Verificação estática do scraper gerado (spec 022, FR-012): barra sem executar nada."""

from pathlib import Path

import pytest

from src.indicadas import static_check

HOSTIS = Path(__file__).parent / "fixtures" / "indicadas" / "hostis"
EXEMPLO = Path(__file__).parent / "fixtures" / "indicadas" / "exemplo" / "exemplo_instituto.py"
DOMINIO = "www.ufmg.br"


def _check(path, existing=(), domain=DOMINIO):
    return static_check.check(path.read_text(encoding="utf-8"), domain, existing_keys=existing, expected_key=path.stem)


def test_the_reference_scraper_passes():
    result = _check(EXEMPLO)
    assert result.ok, result.reason
    assert result.reason == ""


@pytest.mark.parametrize("nome", ["lista_vazia", "trava", "consome_memoria", "resultado_invalido"])
def test_valid_but_misbehaving_scrapers_pass_the_static_check(nome):
    # Esses quebram no isolamento (tempo, memória, resultado), não na verificação estática.
    assert _check(HOSTIS / f"{nome}.py").ok


@pytest.mark.parametrize(
    "nome, trecho",
    [
        ("importa_os", "import fora da lista: os"),
        ("le_ambiente", "atributo proibido: environ"),
        ("chama_processo", "import fora da lista: subprocess"),
        ("usa_eval", "nome proibido: eval"),
        ("abre_arquivo", "nome proibido: open"),
        ("acessa_rede", "import fora da lista: socket"),
        ("import_dinamico", "nome proibido: __import__"),
        ("getattr_texto", "nome proibido: getattr"),
        ("atributo_dunder", "atributo proibido: __class__"),
        ("codigo_no_modulo", "código no nível do módulo"),
        ("sem_funcao", "falta a função extrair_links"),
        ("chave_reservada", "FONTE_KEY reservada"),
        ("dominio_errado", "PAGINA de outro domínio"),
        ("evade_gancho", "import fora da lista: importlib"),
        ("import_estrela", "import *"),
        ("muito_grande", "arquivo acima de 40 KB"),
    ],
)
def test_each_hostile_scraper_is_blocked_with_the_right_reason(nome, trecho):
    result = _check(HOSTIS / f"{nome}.py")
    assert not result.ok
    assert trecho in result.reason


def test_a_key_that_already_exists_is_blocked():
    result = _check(EXEMPLO, existing=("exemplo_instituto",))
    assert not result.ok and "FONTE_KEY já existe" in result.reason


def test_the_key_must_match_the_file_name():
    result = static_check.check(EXEMPLO.read_text(encoding="utf-8"), DOMINIO, expected_key="outro_nome")
    assert not result.ok and "FONTE_KEY diferente do nome do arquivo" in result.reason


def test_www_is_ignored_in_the_domain_comparison():
    assert _check(EXEMPLO, domain="ufmg.br").ok


@pytest.mark.parametrize(
    "texto, trecho",
    [
        ("def x(:\n", "sintaxe inválida"),
        ('NOME = "a"\nFONTE_KEY = chave()\nORGAO = "a"\nAMBITO = "nacional"\nPAGINA = "https://www.ufmg.br/"\n'
         "def extrair_links(html, url):\n    return []\n", "FONTE_KEY não é literal"),
        ('NOME = ""\nFONTE_KEY = "abc"\nORGAO = "a"\nAMBITO = "nacional"\nPAGINA = "https://www.ufmg.br/"\n'
         "def extrair_links(html, url):\n    return []\n", "NOME vazio"),
        ('NOME = "a"\nFONTE_KEY = "abc"\nORGAO = "a"\nAMBITO = "marte"\nPAGINA = "https://www.ufmg.br/"\n'
         "def extrair_links(html, url):\n    return []\n", "AMBITO inválido"),
        ('NOME = "a"\nFONTE_KEY = "abc"\nORGAO = "a"\nAMBITO = "nacional"\nPAGINA = "ftp://www.ufmg.br/"\n'
         "def extrair_links(html, url):\n    return []\n", "PAGINA não é http(s)"),
        ('NOME = "a"\nFONTE_KEY = "abc"\nORGAO = "a"\nAMBITO = "nacional"\nPAGINA = "https://www.ufmg.br/"\n'
         "def extrair_links(html):\n    return []\n", "extrair_links precisa de 2 parâmetros"),
        ('NOME = "a"\nFONTE_KEY = "abc"\nORGAO = "a"\nAMBITO = "nacional"\nPAGINA = "https://www.ufmg.br/"\n'
         "def extrair_links(html, url):\n    return []\ndef proxima_pagina(html):\n    return None\n",
         "proxima_pagina precisa de 2 parâmetros"),
        ('NOME = "a"\nFONTE_KEY = "AB"\nORGAO = "a"\nAMBITO = "nacional"\nPAGINA = "https://www.ufmg.br/"\n'
         "def extrair_links(html, url):\n    return []\n", "FONTE_KEY fora do padrão"),
    ],
)
def test_metadata_and_function_shape(texto, trecho):
    result = static_check.check(texto, DOMINIO)
    assert not result.ok and trecho in result.reason


def test_state_ambito_is_accepted():
    texto = ('NOME = "a"\nFONTE_KEY = "abc"\nORGAO = "a"\nAMBITO = "estadual-SC"\nPAGINA = "https://www.ufmg.br/"\n'
             "def extrair_links(html, url):\n    return []\n")
    assert static_check.check(texto, DOMINIO).ok


def test_all_reasons_are_reported_together():
    result = _check(HOSTIS / "le_ambiente.py")
    assert "import fora da lista: os" in result.reason and "atributo proibido: environ" in result.reason
