"""Links de edital em páginas de listagem reais (spec 015, R6): funções puras, sem rede."""

from pathlib import Path

import pytest

from src.components.sources.listing_links import (
    candidate_links,
    links_to,
    menu_links,
    next_page,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "fontes_comunidade"
UFMG = "https://www.ufmg.br/prpq/editais/"
UFMG_UPLOADS = "https://www.ufmg.br/prpq/wp-content/uploads/2026/"
UFES = "https://prppg.ufes.br/editais"


def page(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def urls(links):
    return [link["url"] for link in links]


def test_simple_list_keeps_the_editais_and_drops_menu_and_support():
    links = candidate_links(page("lista_simples.html"), UFMG)
    found = urls(links)
    assert found[:6] == [
        UFMG_UPLOADS + "09/Edital-08_2026-PROBIC.docx.pdf",
        UFMG_UPLOADS + "09/Edital-09_2026-PIC-JR-FAPEMIG.docx.pdf",
        UFMG_UPLOADS + "11/Edital-09_2026-PIC-JR-FAPEMIG-suplementar.pdf",
        UFMG_UPLOADS + "04/Edital-04_2026-PIBIC.docx.pdf",
        UFMG_UPLOADS + "04/Edital-05_2026-PIBIC-AF.docx.pdf",
        UFMG_UPLOADS + "04/Edital-06_2026-PIBITI.docx.pdf",
    ]
    # Notícia de chamada no mesmo site: candidata (a IA decide se é edital).
    assert found[6].startswith("https://www.ufmg.br/prpq/noticia/chamada-cnpq-mir")
    assert len(found) == 7
    joined = " ".join(found)
    for dropped in ("Errata", "Anexo-I", "resultado-", "chamadas-prpq", "editais-e-chamadas", "mailto"):
        assert dropped not in joined
    assert links[0]["texto"].startswith("Edital PRPq 08/2026")


def test_hint_css_selector_reads_only_inside_the_block():
    html = page("lista_com_dica.html")
    without_hint = urls(candidate_links(html, UFES))
    assert len(without_hint) == 5  # o PIBITI e quatro links da barra lateral
    with_hint = candidate_links(html, UFES, {"seletor_css": "div.editais", "padrao_link": ""})
    assert urls(with_hint) == [
        "https://prppg.ufes.br/sites/prppg.ufes.br/files/field/anexo/"
        "edital_dp_prppg_n._04_2026_-_pibiti_2026_2027-1.pdf"
    ]  # modelo e termo de confidencialidade saem como apoio; fragmento removido


def test_hint_link_pattern():
    html = page("lista_com_dica.html")
    links = candidate_links(html, UFES, {"seletor_css": "", "padrao_link": r"/files/field/anexo/"})
    assert len(links) == 1 and links[0]["texto"] == "Edital - PIBITI 2026/2027"


def test_invalid_hints_are_ignored():
    html = page("lista_com_dica.html")
    assert len(candidate_links(html, UFES, {"seletor_css": "div[", "padrao_link": "(["})) == 5


def test_next_page_follows_rel_next():
    assert next_page(page("lista_paginada.html"), UFMG) == "https://www.ufmg.br/prpq/editais/page/2/"
    assert next_page(page("lista_paginada_p2.html"), UFMG + "page/2/") == (
        "https://www.ufmg.br/prpq/editais/page/3/"
    )
    assert next_page(page("lista_simples.html"), UFMG) is None


def test_next_page_by_text_on_the_same_host():
    html = (
        '<a href="https://outro.br/p2">Próxima</a>'
        '<a href="/lista?p=2">Próxima »</a>'
    )
    assert next_page(html, "https://exemplo.edu.br/lista") == "https://exemplo.edu.br/lista?p=2"


def test_second_page_drops_other_host_pages():
    found = urls(candidate_links(page("lista_paginada_p2.html"), UFMG + "page/2/"))
    assert len(found) == 3
    assert not any("periodicos.capes" in url for url in found)


def test_js_page_has_no_candidates():
    html = page("lista_js_vazia.html")
    assert candidate_links(html, "https://fapemig.br/pt/chamadas_abertas_oportunidades_fapemig/") == []


def test_news_page_has_no_candidates():
    assert candidate_links(page("noticia.html"), "https://www.ufmg.br/prpq/noticia/chamada/") == []


def test_pdf_wins_over_page_with_the_same_text():
    html = (
        '<a href="/editais/edital-3">Edital 3/2026 de apoio à pesquisa</a>'
        '<a href="/files/edital-3.pdf">Edital 3/2026 de apoio à pesquisa</a>'
        '<a href="/files/edital-4.pdf">Edital</a>'
        '<a href="/files/edital-5.pdf">Edital</a>'
    )
    found = urls(candidate_links(html, "https://exemplo.edu.br/editais/"))
    assert found == [
        "https://exemplo.edu.br/files/edital-3.pdf",
        "https://exemplo.edu.br/files/edital-4.pdf",
        "https://exemplo.edu.br/files/edital-5.pdf",
    ]


@pytest.mark.parametrize(
    "href, text",
    [
        ("#topo", "Edital 1/2026 de pesquisa"),
        ("javascript:void(0)", "Edital 1/2026 de pesquisa"),
        ("/arquivos/edital.zip", "Edital 1/2026 de pesquisa"),
        ("/imagens/edital.png", "Edital 1/2026 de pesquisa"),
        ("https://outro.br/edital-1", "Edital 1/2026 de pesquisa"),
        ("/editais/", "Edital 1/2026 de pesquisa"),
        ("/sobre", "Sobre a instituição e sua história"),
        ("/editais/1", "Edital"),
    ],
)
def test_rejected_links(href, text):
    assert candidate_links(f'<a href="{href}">{text}</a>', "https://exemplo.edu.br/editais/") == []


def test_other_host_document_is_accepted():
    html = '<a href="https://drive.exemplo.br/arquivos/chamada-7.pdf">Chamada 7/2026</a>'
    assert urls(candidate_links(html, "https://exemplo.edu.br/editais/")) == [
        "https://drive.exemplo.br/arquivos/chamada-7.pdf"
    ]


def test_links_to():
    html = page("lista_simples.html")
    assert links_to(html, UFMG, UFMG_UPLOADS + "09/Edital-08_2026-PROBIC.docx.pdf#page=2")
    assert not links_to(html, UFMG, "https://www.ufmg.br/prpq/outro-edital.pdf")


def test_menu_links_rank_by_word():
    found = menu_links(page("home_instituicao.html"), "https://www.ufmg.br/prpq/", ["editais", "chamadas"])
    assert found[0] == "https://www.ufmg.br/prpq/editais/?o=aberto"
    assert found[-1] == "https://www.ufmg.br/prpq/chamadas-prpq/"
