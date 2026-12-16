"""Retrato do acervo para a checagem da spec 017."""

import shutil
from pathlib import Path

from src.components.transforms import collection_index
from src.components.transforms.edital_identity import AmendmentTarget, signature

ACERVO = Path(__file__).resolve().parent / "fixtures" / "duplicatas" / "acervo"


def copy_acervo(tmp_path):
    shutil.copytree(ACERVO, tmp_path / "acervo")
    return str(tmp_path / "acervo" / "output"), str(tmp_path / "acervo" / "arquivo")


def test_load_reads_output_and_archive(tmp_path):
    index = collection_index.load(*copy_acervo(tmp_path))
    assert len(index) == 8
    archived = [item for item in index if item.arquivado]
    assert [item.fonte_key for item in archived] == ["horizon"]


def test_unreadable_file_is_skipped(tmp_path, caplog):
    output, archive = copy_acervo(tmp_path)
    Path(output, "quebrado.json").write_text("{nao é json", encoding="utf-8")
    index = collection_index.load(output, archive)
    assert len(index) == 8
    assert "arquivo ilegível ignorado" in caplog.text


def test_find_cnpq_with_other_spelling(tmp_path):
    index = collection_index.load(*copy_acervo(tmp_path))
    found = collection_index.find(index, signature("Chamada CNPq nº 038/2026", "Conselho Nacional de Desenvolvimento Científico e Tecnológico", "2027-03-02"))
    assert found.fonte_key == "cnpq" and found.own_source


def test_find_ignores_own_link(tmp_path):
    index = collection_index.load(*copy_acervo(tmp_path))
    cnpq = next(item for item in index if item.fonte_key == "cnpq" and item.assinatura.numero == 38)
    assert collection_index.find(index, cnpq.assinatura, exclude_link=cnpq.link) is None


def test_find_archived(tmp_path):
    index = collection_index.load(*copy_acervo(tmp_path))
    found = collection_index.find(index, signature("Accessible and available travel facilitation", "Comissão Europeia", "2026-11-05"))
    assert found is not None and found.arquivado


def test_find_target(tmp_path):
    index = collection_index.load(*copy_acervo(tmp_path))
    assert collection_index.find_target(index, AmendmentTarget(3, 2026, frozenset({"ufes"}))).fonte_key == "fontes_comunidade"
    assert collection_index.find_target(index, AmendmentTarget(3, 2026)).fonte_key == "fontes_comunidade"  # único 3/2026
    assert collection_index.find_target(index, AmendmentTarget(3, 2026, frozenset({"fapes"}))) is None
    assert collection_index.find_target(index, AmendmentTarget(4, 2026)) is None


# ---- SC-001 e SC-002 sobre o acervo de teste ------------------------------------------------

import pytest  # noqa: E402

RECOGNIZED = [
    ("Chamada CNPq nº 038/2026", "Conselho Nacional de Desenvolvimento Científico e Tecnológico", "2027-03-02", "cnpq"),
    ("CHAMADA PÚBLICA CNPq N.º 38/2026 – Ciência e Tecnologia", "CNPq", "", "cnpq"),
    ("Edital CAPES nº 22/2026 - PDSE", "CAPES", "2027-03-18", "capes"),
    ("EDITAL Nº 022/2026 – Doutorado Sanduíche", "Coordenação de Aperfeiçoamento de Pessoal de Nível Superior", "2027-03-18", "capes"),
    ("Edital CONIF/DIRINTER nº 11/2026", "CONIF", "2027-02-22", "conif"),
    ("Chamada CNPq/CAPES 30/2026 - MAI/DAI", "CAPES", "2026-12-11", "cnpq"),
    ("Edital FAPES 28-2026 Elas Inovam", "Fundação de Amparo à Pesquisa e Inovação do Espírito Santo", "2026-12-22", "fapes"),
    ("Programa de Investimento em Startups Inovadoras – 2ª Rodada", "Financiadora de Estudos e Projetos", "", "finep"),
    ("Accessible and Available Travel Facilitation", "Comissão Europeia", "2026-11-05", "horizon"),
    ("Edital nº 3/2026 – Apoio a Grupos de Pesquisa", "UFES", "2027-03-10", "fontes_comunidade"),
]

LOOKALIKES = [
    ("Chamada CNPq nº 38/2025", "CNPq", "2027-03-02"),  # outro ano
    ("Edital nº 22/2026", "UFES", "2027-03-18"),  # outro órgão
    ("Programa de Investimento em Startups Inovadoras – 3ª Rodada", "FINEP", ""),  # título parecido
    ("Programa de Investimento em Startups Inovadoras – 2ª Rodada", "FINEP", "2027-05-01"),  # sem número, outro prazo
    ("Edital FAPES nº 29/2026", "FAPES", "2026-12-22"),  # outro número
]


@pytest.mark.parametrize("nome, orgao, prazo, fonte", RECOGNIZED)
def test_sc001_versions_are_recognized(tmp_path, nome, orgao, prazo, fonte):
    index = collection_index.load(*copy_acervo(tmp_path))
    found = collection_index.find(index, signature(nome, orgao, prazo), exclude_link="https://comunidade/x")
    assert found is not None and found.fonte_key == fonte


@pytest.mark.parametrize("nome, orgao, prazo", LOOKALIKES)
def test_sc002_lookalikes_are_new(tmp_path, nome, orgao, prazo):
    index = collection_index.load(*copy_acervo(tmp_path))
    assert collection_index.find(index, signature(nome, orgao, prazo)) is None
