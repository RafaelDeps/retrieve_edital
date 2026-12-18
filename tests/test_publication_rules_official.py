"""Fluxo contínuo só com o documento oficial (spec 023, US2): a regra pura."""

import pytest

from src.components.transforms import publication_rules as rules
from src.domain.models import EditalDomain, RawEdital


def edital(prazo="", descricao="Apoio a projetos de pesquisa.", nome="EDITAL Nº 35/2026 - CHAMADA", modalidade=""):
    return EditalDomain(
        nome=nome, descrição=descricao, orgão_fomento="CNPq", categoria="pesquisa", status="aberto", data_abertura="",
        data_encerramento=prazo, link="https://x.br/e", cronograma=[], tags=[], modalidade=modalidade,
    )


def raw(official=True, **kw):
    return RawEdital(title="Chamada 35/2026", url="https://x.br/e", official_document=official, **kw)


def test_the_default_is_an_official_document():
    assert RawEdital(title="t", url="u").official_document is True


def test_an_official_document_without_deadline_is_continuous_flow():
    assert rules.resolve_modalidade_and_origin(edital(), raw(True), document_read=True) == (
        rules.MODALITY_CONTINUOUS, rules.ORIGIN_NO_DEADLINE)


def test_a_non_official_text_without_deadline_proves_nothing():
    assert rules.resolve_modalidade_and_origin(edital(), raw(False), document_read=True) == ("", "")


@pytest.mark.parametrize(
    "item, declared",
    [
        (edital(descricao="Chamada em fluxo contínuo, sem data de encerramento."), raw(False)),
        (edital(nome="Programa X (fluxo contínuo)"), raw(False)),
        (edital(modalidade="fluxo-contínuo"), raw(False)),
        (edital(), raw(False, raw_modalidade="fluxo-contínuo")),
    ],
)
def test_an_explicit_declaration_always_counts(item, declared):
    assert rules.resolve_modalidade_and_origin(item, declared, document_read=True)[0] == rules.MODALITY_CONTINUOUS


@pytest.mark.parametrize(
    "item, source, document_read, expected",
    [
        (edital(), raw(False), True, True),
        (edital(), raw(True), True, False),                       # oficial: continua como hoje
        (edital(), raw(False), False, False),                     # nada foi lido: não há dedução a barrar
        (edital(prazo="2027-03-10"), raw(False), True, False),    # com prazo, publica normal
        (edital(descricao="Fluxo contínuo."), raw(False), True, False),  # declarado
        (edital(), raw(False, raw_modalidade="fluxo-contínuo"), True, False),
    ],
)
def test_requires_official_document(item, source, document_read, expected):
    assert rules.requires_official_document(item, source, document_read) is expected


def test_the_refusal_reason_is_the_one_in_the_spec():
    assert rules.REASON_NO_OFFICIAL_DOCUMENT == "sem documento oficial para confirmar o prazo"
