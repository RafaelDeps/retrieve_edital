"""Identidade do edital para a checagem contra o acervo (spec 017)."""

import pytest

from src.components.transforms.edital_identity import (
    agency_keys,
    amendment_target,
    fonte_label,
    number_year,
    same_edital,
    signature,
    title_key,
)

# ---- número/ano: as formas reais do acervo ---------------------------------------------


@pytest.mark.parametrize(
    "nome, expected",
    [
        ("CHAMADA CNPQ Nº 38/2026 - CIÊNCIA, TECNOLOGIA E INOVAÇÃO", (38, 2026)),
        ("EDITAL Nº 22/2026 - PROGRAMA INSTITUCIONAL DE DOUTORADO SANDUÍCHE NO EXTERIOR (PDSE)", (22, 2026)),
        ("EDITAL CONIF/DIRINTER Nº 11, DE 3 DE DEZEMBRO DE 2026 - CHAMADA PÚBLICA", (11, 2026)),
        ("CHAMADA CNPQ/CAPES Nº 30/2026 - PROGRAMA DE MESTRADO", (30, 2026)),
        ("EDITAL FAPES Nº 28/2026 – ELAS INOVAM", (28, 2026)),
        ("Edital n.º 009/2026", (9, 2026)),
        ("EDITAL N° 9-2026", (9, 2026)),
        ("Chamada Pública MCTI/CNPq nº 12/2026", (12, 2026)),
        ("PROGRAMA DE INVESTIMENTO EM STARTUPS INOVADORAS 2ª RODADA", (None, None)),
        ("ACCESSIBLE AND AVAILABLE TRAVEL FACILITATION", (None, None)),
    ],
)
def test_number_year(nome, expected):
    assert number_year(nome) == expected


# ---- órgão -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "orgao",
    [
        "CNPq",
        "CNPQ",
        "Conselho Nacional de Desenvolvimento Científico e Tecnológico",
        "CNPq - Conselho Nacional de Desenvolvimento Científico e Tecnológico",
    ],
)
def test_agency_spellings_are_the_same(orgao):
    assert "cnpq" in agency_keys(orgao)


def test_agencies_cited_in_the_name():
    assert {"cnpq", "capes"} <= agency_keys("CNPQ", "CHAMADA CNPQ/CAPES Nº 30/2026 - PROGRAMA")


def test_composite_agency():
    assert "ifes" in agency_keys("PRPPG/IFES")


def test_title_key_ignores_number_and_agency():
    assert title_key("Chamada CNPq nº 38/2026 - Ciência e Tecnologia") == title_key("CHAMADA Nº 038/2026 – CIÊNCIA E TECNOLOGIA")


# ---- same_edital: a tabela do contrato --------------------------------------------------


def sig(nome, orgao, prazo=""):
    return signature(nome, orgao, prazo)


CNPQ_12 = sig("Chamada CNPq nº 12/2026", "CNPq", "2027-03-15")


@pytest.mark.parametrize(
    "other, expected",
    [
        (sig("CHAMADA CNPQ Nº 012/2026 - PROGRAMA X", "Conselho Nacional de Desenvolvimento Científico e Tecnológico", "2027-03-15"), True),
        (sig("Chamada CNPq 12/2026", "CNPq", "2027-03-20"), True),  # prazo diferente: o mesmo (FR-006)
        (sig("Chamada CNPq 12/2026", "CNPq", ""), True),
        (sig("Chamada CNPq 12/2025", "CNPq", "2027-03-15"), False),
        (sig("Chamada 12/2026", "CAPES", "2027-03-15"), False),
    ],
)
def test_same_edital_with_number(other, expected):
    assert same_edital(CNPQ_12, other) is expected


def test_same_number_but_unrelated_titles():
    # Caso real (16/12/2026): a CAPES publicou dois editais diferentes como "23/2026".
    parfor = sig("EDITAL Nº 23/2026 - PROGRAMA NACIONAL DE FORMAÇÃO DE PROFESSORES DA EDUCAÇÃO BÁSICA (PARFOR)", "CAPES", "2027-03-10")
    pdai = sig("EDITAL N° 23/2026 – PROGRAMA DE DESENVOLVIMENTO ACADÊMICO INDÍGENA (PDAI)", "CAPES", "2026-12-21")
    assert not same_edital(parfor, pdai)
    assert same_edital(parfor, sig("Edital CAPES 23/2026 - Parfor", "CAPES"))
    assert same_edital(parfor, sig("Edital CAPES nº 23/2026", "CAPES"))


def test_same_number_different_agency():
    assert not same_edital(sig("Edital 01/2026", "UFES"), sig("Edital 01/2026", "FAPES"))


def test_same_number_different_year():
    assert not same_edital(sig("Edital FAPES 05/2026", "FAPES"), sig("Edital FAPES 05/2025", "FAPES"))


STARTUPS = sig("PROGRAMA DE INVESTIMENTO EM STARTUPS INOVADORAS 2ª RODADA", "FINEP", "2027-01-30")


def test_without_number_title_and_deadline():
    assert same_edital(STARTUPS, sig("Programa de Investimento em Startups Inovadoras – 2ª rodada", "Financiadora de Estudos e Projetos", "2027-01-30"))


def test_without_number_different_deadline():
    assert not same_edital(STARTUPS, sig("Programa de Investimento em Startups Inovadoras 2ª rodada", "FINEP", "2027-02-28"))


def test_without_number_both_without_deadline():
    assert same_edital(sig("Programa Startups Inovadoras", "FINEP"), sig("PROGRAMA STARTUPS INOVADORAS", "FINEP"))


def test_without_number_only_similar_title():
    assert not same_edital(STARTUPS, sig("Programa de Investimento em Startups 3ª rodada", "FINEP", "2027-01-30"))


def test_number_on_one_side_only_needs_title_and_deadline():
    assert not same_edital(sig("Edital 3/2026 - Apoio a grupos", "UFES", "2027-03-10"), sig("Apoio a grupos de pesquisa", "UFES", "2027-03-10"))


# ---- alterações ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "titulo, expected",
    [
        ("Retificação nº 1 do Edital 3/2026", (3, 2026)),
        ("Errata ao Edital PRPPG nº 13/2026", (13, 2026)),
        ("Prorrogação de prazo – Edital 09/2026", (9, 2026)),
        ("Retificação nº 1 - Edital 3/2026", (3, 2026)),
        ("Edital Suplementar FAPESC n.º 66/2025", None),
        ("Edital nº 3/2026", None),
        ("Resultado final do Edital 3/2026", None),
    ],
)
def test_amendment_target(titulo, expected):
    target = amendment_target(titulo)
    assert (None if target is None else (target.numero, target.ano)) == expected


def test_amendment_cited_only_in_the_text():
    text = "UNIVERSIDADE X\nRETIFICACAO N 1\nA Pro-Reitoria torna publica a retificacao do Edital n 3/2026, item 5."
    target = amendment_target("Documento", "https://x.edu.br/files/doc.pdf", texto_inicio=text)
    assert (target.numero, target.ano) == (3, 2026)


def test_amendment_keeps_agency():
    target = amendment_target("Retificação do Edital CNPq 12/2026", orgao="CNPq")
    assert "cnpq" in target.orgaos


# ---- nomes de fonte ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "key, label",
    [("cnpq", "CNPq"), ("prppg_ifes", "PRPPG/IFES"), ("horizon", "Horizon Europe"),
     ("comunidade", "indicação da comunidade"), ("fontes_comunidade", "indicação da comunidade")],
)
def test_fonte_label(key, label):
    assert fonte_label(key) == label
