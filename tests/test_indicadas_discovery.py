"""Descoberta dos scrapers aprovados (spec 022, FR-015): metadados por `ast`, arquivo ruim isolado."""

import hashlib
from pathlib import Path

from src.indicadas import discovery

EXEMPLO = Path(__file__).parent / "fixtures" / "indicadas" / "exemplo" / "exemplo_instituto.py"


def _scraper(folder, key, replace=None):
    text = EXEMPLO.read_text(encoding="utf-8").replace("exemplo_instituto", key)
    for old, new in (replace or {}).items():
        text = text.replace(old, new)
    path = folder / f"{key}.py"
    path.write_text(text, encoding="utf-8")
    return path


def test_reads_the_metadata_of_each_scraper(tmp_path):
    path = _scraper(tmp_path, "ufmg_prpq")
    found = discovery.discover(str(tmp_path))
    assert found.ignorados == []
    scraper = found.scrapers[0]
    assert (scraper.fonte_key, scraper.nome, scraper.orgao, scraper.ambito) == (
        "ufmg_prpq", "Exemplo Instituto", "UFMG PRPq", "institucional")
    assert scraper.pagina == "https://www.ufmg.br/prpq/editais/"
    assert scraper.navegador is False
    assert scraper.path == str(path)
    assert scraper.hash == hashlib.sha256(path.read_bytes()).hexdigest()


def test_navegador_flag_is_read(tmp_path):
    _scraper(tmp_path, "com_js", {'AMBITO = "institucional"': 'AMBITO = "institucional"\nNAVEGADOR = True'})
    assert discovery.discover(str(tmp_path)).scrapers[0].navegador is True


def test_sorted_by_key_and_ignores_init_and_other_files(tmp_path):
    _scraper(tmp_path, "zeta_site")
    _scraper(tmp_path, "alfa_site")
    (tmp_path / "__init__.py").write_text('"""pacote"""\n', encoding="utf-8")
    (tmp_path / "LEIAME.md").write_text("não é scraper", encoding="utf-8")
    found = discovery.discover(str(tmp_path))
    assert [s.fonte_key for s in found.scrapers] == ["alfa_site", "zeta_site"]
    assert found.ignorados == []


def test_the_file_is_never_executed(tmp_path):
    marcador = tmp_path / "executou.txt"
    _scraper(tmp_path, "efeito", {"NOME =": f'open({str(marcador)!r}, "w").write("x")\nNOME ='})
    found = discovery.discover(str(tmp_path))
    assert not marcador.exists()
    assert found.scrapers == []
    assert found.ignorados[0][0] == "efeito.py"


def test_a_bad_file_is_ignored_with_the_reason_and_the_others_survive(tmp_path):
    _scraper(tmp_path, "bom_site")
    (tmp_path / "quebrado.py").write_text("def x(:\n", encoding="utf-8")
    sem_constante = _scraper(tmp_path, "sem_pagina")
    sem_constante.write_text(sem_constante.read_text(encoding="utf-8").replace('PAGINA = "https://www.ufmg.br/prpq/editais/"\n', ""))
    _scraper(tmp_path, "cnpq")  # chave reservada
    outro_nome = _scraper(tmp_path, "nome_certo")
    outro_nome.rename(tmp_path / "nome_errado.py")
    found = discovery.discover(str(tmp_path))
    assert [s.fonte_key for s in found.scrapers] == ["bom_site"]
    motivos = dict(found.ignorados)
    assert "sintaxe inválida" in motivos["quebrado.py"]
    assert "falta a constante PAGINA" in motivos["sem_pagina.py"]
    assert "FONTE_KEY reservada" in motivos["cnpq.py"]
    assert "diferente do nome do arquivo" in motivos["nome_errado.py"]


def test_a_merged_scraper_that_breaks_the_rules_is_ignored(tmp_path):
    _scraper(tmp_path, "mal_comportado", {"import re": "import re\nimport os"})
    found = discovery.discover(str(tmp_path))
    assert found.scrapers == []
    assert "import fora da lista: os" in found.ignorados[0][1]


def test_missing_folder_is_empty(tmp_path):
    found = discovery.discover(str(tmp_path / "nao_existe"))
    assert found.scrapers == [] and found.ignorados == []
