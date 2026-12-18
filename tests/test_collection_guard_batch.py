"""Repetidos dentro do mesmo lote (spec 023, US1): o mesmo edital por dois caminhos vira um card só."""

import logging
from datetime import date

import pytest

from src import community_complements_store as complements
from src.components.transforms.collection_guard import CollectionGuard
from src.domain.models import EditalDomain

TODAY = date(2026, 12, 17)
PIC = "EDITAL PRPq Nº 09/2026 - PROGRAMA INSTITUCIONAL DE BOLSAS DE INICIAÇÃO CIENTÍFICA JÚNIOR PIC-JR"


def edital(nome=PIC, link="https://www.ufmg.br/prpq/edital-09.pdf", orgao="UFMG", prazo="2027-02-10", fonte="indicadas", **kw):
    base = dict(
        nome=nome, descrição="Bolsas de iniciação científica júnior.", orgão_fomento=orgao, categoria="pesquisa",
        status="aberto", data_abertura="", data_encerramento=prazo, link=link, cronograma=[], tags=["pesquisa"],
        anexos=[], fonte_key=fonte,
    )
    base.update(kw)
    return EditalDomain(**base)


@pytest.fixture
def guard(tmp_path):
    return CollectionGuard(str(tmp_path / "out"), str(tmp_path / "arq"), str(tmp_path / "complementos.json"), TODAY,
                           index_loader=lambda out, arq: [])


def test_the_same_edital_twice_in_the_batch_is_one_card(guard):
    page = edital(link="https://www.ufmg.br/prpq/edital-09/")
    pdf = edital(link="https://www.ufmg.br/prpq/wp-content/Edital-09_2026-PIC-JR.pdf")
    outcome = guard.check([page, pdf])
    assert [i.link for i in outcome.to_sink] == [page.link]
    assert list(outcome.duplicates) == [pdf.link] and outcome.duplicates[pdf.link][1] == page.link


def test_different_numbers_stay_separate(guard):
    outcome = guard.check([edital(), edital(nome=PIC.replace("09/2026", "10/2026"), link="https://www.ufmg.br/prpq/edital-10.pdf")])
    assert len(outcome.to_sink) == 2 and outcome.duplicates == {}


def test_the_same_number_of_different_bodies_stays_separate(guard):
    outcome = guard.check([edital(orgao="UFMG"), edital(orgao="CAPES", link="https://www.gov.br/capes/edital-09.pdf",
                                                        nome="EDITAL CAPES Nº 09/2026 - OUTRO PROGRAMA DE BOLSAS")])
    assert len(outcome.to_sink) == 2


def test_the_same_number_of_another_year_stays_separate(guard):
    outcome = guard.check([edital(), edital(nome=PIC.replace("09/2026", "09/2025"), link="https://www.ufmg.br/prpq/edital-09-2025.pdf")])
    assert len(outcome.to_sink) == 2


def test_three_items_of_the_same_edital_leave_one_and_two_duplicates(guard):
    items = [edital(link=f"https://www.ufmg.br/prpq/{n}.pdf") for n in range(3)]
    outcome = guard.check(items)
    assert [i.link for i in outcome.to_sink] == [items[0].link]
    assert set(outcome.duplicates) == {items[1].link, items[2].link}


def test_the_one_with_more_filled_fields_wins(guard):
    poor = edital(link="https://www.ufmg.br/prpq/pagina/", descrição="", anexos=[])
    rich = edital(link="https://www.ufmg.br/prpq/edital-09.pdf", anexos=[{"titulo": "Edital", "link": "https://x/e.pdf", "tipo": "pdf"}],
                  publico_alvo=["graduando"], ambito_geografico="institucional")
    outcome = guard.check([poor, rich])
    assert [i.link for i in outcome.to_sink] == [rich.link]
    assert list(outcome.duplicates) == [poor.link]


def test_a_tie_keeps_the_first(guard):
    first, second = edital(link="https://a.br/1.pdf"), edital(link="https://a.br/2.pdf")
    outcome = guard.check([first, second])
    assert [i.link for i in outcome.to_sink] == [first.link]


def test_the_chosen_one_receives_the_empty_fields_of_the_duplicate(guard, caplog):
    caplog.set_level(logging.INFO)
    chosen = edital(link="https://www.ufmg.br/prpq/edital-09.pdf", publico_alvo=["graduando"], ambito_geografico="institucional",
                    anexos=[{"titulo": "Edital", "link": "https://x/e.pdf", "tipo": "pdf"}])
    other = edital(link="https://www.ufmg.br/prpq/pagina/", valor_estimado=120000.0, trl_exigido="TRL 3")
    guard.check([chosen, other])
    assert chosen.valor_estimado == 120000.0 and chosen.trl_exigido == "TRL 3" and chosen.publico_alvo == ["graduando"]
    assert "campos completados" in caplog.text and "valor_estimado" in caplog.text


def test_the_duplicate_is_logged_with_the_usual_message_and_recorded(guard, caplog, tmp_path):
    caplog.set_level(logging.INFO)
    a, b = edital(link="https://a.br/1.pdf"), edital(link="https://a.br/2.pdf")
    guard.check([a, b])
    assert "Já está no portal por" in caplog.text and b.link in caplog.text
    recorded = complements.load(str(tmp_path / "complementos.json"))["duplicatas"]
    assert list(recorded) == [b.link] and a.link in str(recorded[b.link])


def test_an_item_already_in_the_collection_and_a_batch_duplicate_are_each_handled_by_its_rule(tmp_path):
    from src.components.transforms import collection_index
    from src.components.transforms.edital_identity import signature

    published = collection_index.PublishedEdital(
        caminho=str(tmp_path / "x.json"), fonte_key="capes", link="https://capes/22.pdf", nome="EDITAL Nº 22/2026 - PDSE",
        assinatura=signature("EDITAL Nº 22/2026 - PDSE", "CAPES", "2027-01-10"))
    (tmp_path / "x.json").write_text('{"nome": "EDITAL Nº 22/2026 - PDSE", "link": "https://capes/22.pdf"}', encoding="utf-8")
    guard = CollectionGuard(str(tmp_path / "out"), str(tmp_path / "arq"), str(tmp_path / "c.json"), TODAY,
                            index_loader=lambda o, a: [published])
    in_collection = edital(nome="EDITAL Nº 22/2026 - PDSE", orgao="CAPES", link="https://uni/22.pdf", prazo="2027-01-10")
    first, second = edital(link="https://a.br/1.pdf"), edital(link="https://a.br/2.pdf")
    outcome = guard.check([in_collection, first, second])
    assert [i.link for i in outcome.to_sink] == [first.link]
    assert set(outcome.duplicates) == {in_collection.link, second.link}


def test_items_without_number_are_only_grouped_by_title_and_deadline(guard):
    a = edital(nome="Programa de Apoio à Pesquisa Aplicada", link="https://a.br/1", prazo="2027-02-01")
    b = edital(nome="Programa de Apoio à Pesquisa Aplicada", link="https://a.br/2", prazo="2027-02-01")
    c = edital(nome="Programa de Apoio à Pesquisa Aplicada", link="https://a.br/3", prazo="2027-05-01")
    outcome = guard.check([a, b, c])
    assert [i.link for i in outcome.to_sink] == [a.link, c.link]
