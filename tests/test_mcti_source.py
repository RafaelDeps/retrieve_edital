"""Regras da fonte MCTI (spec 021): listagem, janela, filtro sem IA, links do edital, CNPq/Finep."""

import functools
from datetime import date
from pathlib import Path

import pytest

from src.components.sources import mcti_source as m

FIXTURES = Path(__file__).parent / "fixtures" / "mcti"
PAGE = "https://www.gov.br/mcti/pt-br/acompanhe-o-mcti/noticias/2026/12/noticia"


@functools.lru_cache(maxsize=None)
def _read(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def _noticia(titulo, chapeu="", linha=""):
    return m.NoticiaMCTI(url=PAGE, titulo=titulo, data=date(2026, 12, 1), chapeu=chapeu, linha_fina=linha)


# ---- listagem e janela ---------------------------------------------------------------------------


def test_parse_listing_from_the_real_page():
    noticias = m.parse_listing(_read("listagem_0.html"))
    assert len(noticias) == 30
    genero = next(n for n in noticias if "violência de gênero" in n.titulo)
    assert genero.chapeu == "EDITAL"
    assert genero.data == date(2026, 12, 15)
    assert genero.url == "https://www.gov.br/mcti/pt-br/acompanhe-o-mcti/noticias/2026/12/cnpq-investe-r-3-milhoes-contra-violencia-de-genero"
    assert genero.linha_fina.startswith("Edital financia estudos")
    # A data do cabeçalho da página ("Atualizado em 26/10/2026") não vaza para os itens.
    assert all(n.data != date(2026, 10, 26) for n in noticias[:5])


@pytest.mark.parametrize(
    "data, dentro",
    [(date(2026, 6, 17), True), (date(2026, 6, 16), False), (date(2026, 12, 16), True)],
)
def test_within_the_6_month_window(data, dentro):
    assert m.within_window(data, date(2026, 12, 17), 6) is dentro


def test_window_start_on_short_months():
    assert m.window_start(date(2026, 8, 31), 6) == date(2026, 2, 28)


@pytest.mark.parametrize(
    "noticia, esperado",
    [
        (_noticia("CNPq investe R$ 4 milhões contra violência de gênero", "EDITAL"), True),
        (_noticia("Granioter Acelera 2026 recebe inscrições", "CHAMADA PÚBLICA"), True),
        (_noticia("INMA abre inscrições para 20 bolsas", "MATA ATLÂNTICA", "As modalidades previstas na chamada têm bolsas"), True),
        (_noticia("Abertos chamamentos para organizações", "SOCIEDADE CIVIL"), True),
        (_noticia("Mulheres vencem o Prêmio Jovem Cientista 2026", "JOVEM CIENTISTA"), False),
        (_noticia("Ceitec prepara fábrica para chips de carbeto de silício", "SEMICONDUTORES"), False),
    ],
)
def test_is_edital_news_without_ai(noticia, esperado):
    assert m.is_edital_news(noticia) is esperado


# ---- links do edital -----------------------------------------------------------------------------


def _links(name):
    return m.edital_links(_read(name), PAGE)


def test_news_without_edital_link():
    assert _links("infraestrutura_sem_link.html") == []


def test_agency_home_page_does_not_count():
    # A notícia da violência de gênero só leva à "página do CNPq" (página inicial).
    assert _links("cnpq_violencia_genero.html") == []


def test_tracking_and_personal_storage_links_do_not_count():
    links = _links("embrapii_aco_cimento.html")
    assert [l.url for l in links] == [
        "https://embrapii.org.br/chamadas-publicas/chamada-interna-no-03-para-projetos-de-alto-impacto-em-descarbonizacao-do-setor-de-aco-e-cimento-giz/"
    ]
    assert links[0].tipo == m.KIND_PAGE


def test_acrobat_viewer_does_not_count_and_the_unit_page_does():
    links = _links("inma_bolsas.html")
    assert all("acrobat.adobe.com" not in l.url for l in links)
    assert [l.url for l in links] == ["https://www.gov.br/inma/pt-br/acesso-a-informacao/editais-inma-2026"]


def test_google_drive_file_is_a_document_with_a_download_address():
    links = _links("granioter_drive.html")
    assert links[0].tipo == m.KIND_DOCUMENT
    assert links[0].download == "https://drive.google.com/uc?export=download&id=1W11h5dleqyV211i8hiT1nHS6KHKg2SX-"


def test_documents_come_before_pages():
    links = _links("finep_300_milhoes.html")
    assert [l.tipo for l in links] == [m.KIND_DOCUMENT, m.KIND_PAGE]


def test_display_file_and_other_news_links():
    html = (
        "<div id='content-core'>"
        "<a href='/inma/pt-br/editais/edital-01-2026.pdf/@@display-file/file'>Acesse o edital</a>"
        "<a href='https://www.gov.br/mcti/pt-br/acompanhe-o-mcti/noticias/2026/11/outra'>Edital anterior</a>"
        "<a href='https://www.facebook.com/sharer.php?u=x'>Compartilhar edital</a>"
        "</div>"
    )
    links = m.edital_links(html, PAGE)
    assert [(l.tipo, l.url) for l in links] == [
        (m.KIND_DOCUMENT, "https://www.gov.br/inma/pt-br/editais/edital-01-2026.pdf/@@display-file/file")
    ]


# ---- CNPq e Finep ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url, executor",
    [
        ("https://www.gov.br/cnpq/pt-br/chamadas/chamada-11-2026.pdf", "cnpq"),
        ("http://memoria2.cnpq.br/web/guest", "cnpq"),
        ("https://carloschagas.cnpq.br/", "cnpq"),
        ("https://www.finep.gov.br/documents/edital.pdf", "finep"),
        ("https://financiamento.finep.gov.br/", "finep"),
        ("https://cadastro.finep.gov.br/cadastro/signin", "finep"),
        ("https://www.gov.br/inma/pt-br/editais", ""),
        ("https://embrapii.org.br/chamadas-publicas/x", ""),
        ("https://www.gov.br/capes/pt-br/editais", ""),
    ],
)
def test_executor_of(url, executor):
    assert m.executor_of(url) == executor


@pytest.mark.parametrize(
    "titulo, executor",
    [
        ("Chamada CNPq/MCTI nº 11/2026 – Métodos Alternativos", "cnpq"),
        ("MCTI e CNPq abrem chamada de R$ 300 milhões para pesquisas", "cnpq"),
        ("CNPq investe R$ 4 milhões contra violência de gênero", "cnpq"),
        ("MCTI e Finep anunciam chamadas de R$ 300 milhões", "finep"),
        ("MCTI e MTE lançam edital de R$ 100 milhões para economia solidária", ""),
        ("Embrapii lança edital de até R$ 81 milhões", ""),
    ],
)
def test_title_cites_executor(titulo, executor):
    assert m.title_cites_executor(titulo) == executor


def test_any_cnpq_or_finep_link_skips_the_news():
    links = _links("eureka_noruega.html")
    assert any(l.executor == "finep" for l in links)
    assert all(l.executor == "cnpq" for l in _links("cnpq_mcti_11_2026.html"))


def test_direct_access_uses_a_browser_user_agent():
    # Em 17/12/2026 o gov.br/mcti respondeu 403 ao User-Agent padrão do requests.
    source = m.MctiSource(today=date(2026, 12, 17), environ={})
    assert source.fetcher.direct_session.headers["User-Agent"] == "Mozilla/5.0"
