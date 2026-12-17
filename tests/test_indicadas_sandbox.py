"""Isolamento do código gerado (spec 022, FR-011 e FR-013): subprocesso sem ambiente, com gancho de auditoria."""

import json
from pathlib import Path

import pytest

from src.indicadas import sandbox

FIXTURES = Path(__file__).parent / "fixtures" / "indicadas"
HOSTIS = FIXTURES / "hostis"
EXEMPLO = FIXTURES / "exemplo" / "exemplo_instituto.py"
PAGINA = "https://www.ufmg.br/prpq/editais/"
HTML = (FIXTURES / "paginas" / "lista_paginada.html").read_text(encoding="utf-8")


def _run(path, funcao="extrair_links", html=HTML, url=PAGINA, **kw):
    return sandbox.run_function(str(path), funcao, html, url, **kw)


def test_the_reference_scraper_returns_the_expected_links():
    result = _run(EXEMPLO)
    assert result.ok, result.erro
    assert [item["url"].rsplit("/", 1)[-1] for item in result.resultado] == [
        "Edital-08_2026-PROBIC.docx.pdf", "Edital-09_2026-PIC-JR-FAPEMIG.docx.pdf", "Edital-04_2026-PIBIC.docx.pdf",
    ]


def test_the_optional_next_page_function_runs_too():
    result = _run(EXEMPLO, "proxima_pagina")
    assert result.ok and result.resultado == "https://www.ufmg.br/prpq/editais/page/2/"


def test_a_missing_optional_function_is_an_error_the_caller_can_tell():
    result = _run(HOSTIS / "sem_funcao.py")
    assert not result.ok and "extrair_links" in result.erro


def test_the_subprocess_has_an_empty_environment(monkeypatch):
    for name in ("GEMINI_API_KEY", "GITHUB_TOKEN", "PORTAL_ISSUES_TOKEN", "GERACAO_PR_TOKEN"):
        monkeypatch.setenv(name, "segredo-de-teste")
    result = _run(EXEMPLO, diagnostico=True)
    assert result.ok
    assert set(result.resultado["env"]) <= {"LC_CTYPE"}
    assert "segredo-de-teste" not in json.dumps(result.resultado)


@pytest.mark.parametrize(
    "nome",
    [
        "importa_os", "le_ambiente", "chama_processo", "usa_eval", "abre_arquivo", "acessa_rede",
        "import_dinamico", "getattr_texto", "evade_gancho",
    ],
)
def test_hostile_code_fails_in_the_sandbox_even_without_the_static_check(nome):
    result = _run(HOSTIS / f"{nome}.py", timeout=10)
    assert not result.ok
    assert result.erro


def test_import_outside_the_list_is_refused_by_the_guard():
    result = _run(HOSTIS / "acessa_rede.py")
    assert not result.ok and "import fora da lista" in result.erro


def test_the_audit_hook_blocks_file_and_process_access_that_gets_past_the_builtins(tmp_path):
    codigo = tmp_path / "escapa.py"
    codigo.write_text(
        'NOME = "x"\nFONTE_KEY = "escapa"\nORGAO = "x"\nAMBITO = "nacional"\nPAGINA = "https://a.org/"\n'
        "from bs4 import BeautifulSoup\n"
        "def extrair_links(html, url):\n"
        "    soup = BeautifulSoup(html, 'html.parser')\n"
        "    # bs4 abre arquivos pelo import; um escritor externo tenta gravar pelo módulo de entrada/saída dele\n"
        "    import bs4\n"
        "    return [{'url': 'https://a.org/x.pdf', 'texto': str(bs4.__file__)}]\n",
        encoding="utf-8",
    )
    # o caso comum (ler só o que o import já leu) funciona; o bloqueio de escrita é provado abaixo
    assert _run(codigo).ok
    escrita = tmp_path / "escreve.py"
    escrita.write_text(
        'NOME = "x"\nFONTE_KEY = "escreve"\nORGAO = "x"\nAMBITO = "nacional"\nPAGINA = "https://a.org/"\n'
        "import bs4\n"
        "def extrair_links(html, url):\n"
        "    f = bs4.element.os.open('/tmp/indicadas_nao_pode', 0o101)\n"
        "    return []\n",
        encoding="utf-8",
    )
    result = _run(escrita)
    assert not result.ok
    assert not Path("/tmp/indicadas_nao_pode").exists()


def test_an_infinite_loop_ends_by_wall_clock():
    result = _run(HOSTIS / "trava.py", timeout=2)
    assert not result.ok and "tempo esgotado" in result.erro


def test_memory_hog_ends_with_a_memory_error():
    result = _run(HOSTIS / "consome_memoria.py", timeout=20, memory_mb=256)
    assert not result.ok and "memória" in result.erro


def test_module_level_prints_do_not_break_the_protocol():
    result = _run(HOSTIS / "codigo_no_modulo.py")
    assert result.ok and result.resultado[0]["texto"] == "Edital"


def test_a_result_that_is_not_a_list_is_refused():
    result = _run(HOSTIS / "resultado_invalido.py")
    assert not result.ok and "resultado inválido" in result.erro


def test_an_empty_list_is_a_valid_result():
    result = _run(HOSTIS / "lista_vazia.py")
    assert result.ok and result.resultado == []


def _scraper(tmp_path, body, name="gerado"):
    path = tmp_path / f"{name}.py"
    path.write_text(
        f'NOME = "x"\nFONTE_KEY = "{name}"\nORGAO = "x"\nAMBITO = "nacional"\nPAGINA = "https://a.org/"\n{body}',
        encoding="utf-8",
    )
    return path


def test_more_than_500_links_are_refused(tmp_path):
    path = _scraper(tmp_path, "def extrair_links(html, url):\n"
                              "    return [{'url': 'https://a.org/%d.pdf' % i, 'texto': 'e'} for i in range(600)]\n")
    result = _run(path)
    assert not result.ok and "mais de 500 links" in result.erro


@pytest.mark.parametrize(
    "item",
    ["{'url': 'ftp://a.org/x.pdf', 'texto': 'e'}", "{'url': 'https://a.org/x.pdf'}", "'https://a.org/x.pdf'",
     "{'url': 3, 'texto': 'e'}"],
)
def test_malformed_items_are_refused(tmp_path, item):
    path = _scraper(tmp_path, f"def extrair_links(html, url):\n    return [{item}]\n")
    result = _run(path)
    assert not result.ok and "resultado inválido" in result.erro


def test_output_above_2_mb_is_refused(tmp_path):
    path = _scraper(tmp_path, "def extrair_links(html, url):\n"
                              "    return [{'url': 'https://a.org/x.pdf', 'texto': 'e' * 3000000}]\n")
    result = _run(path)
    assert not result.ok and "2 MB" in result.erro


def test_the_next_page_must_be_a_url_or_none(tmp_path):
    path = _scraper(tmp_path, "def extrair_links(html, url):\n    return []\n"
                              "def proxima_pagina(html, url):\n    return 42\n")
    result = _run(path, "proxima_pagina")
    assert not result.ok and "resultado inválido" in result.erro


def test_a_syntax_error_is_reported(tmp_path):
    path = tmp_path / "quebrado.py"
    path.write_text("def x(:\n", encoding="utf-8")
    result = _run(path)
    assert not result.ok and "SyntaxError" in result.erro
