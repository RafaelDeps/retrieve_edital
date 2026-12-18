"""Motivos em linguagem clara e contagem de tentativas (spec 022, US2)."""

from datetime import date

import pytest

from src import indicadas_store as store
from src.indicadas import generation_run

SEM_LINKS = "<html><body><a href='/x'>menu</a><script>1</script></body></html>"
COM_LINKS = "<html><body>" + "".join(f"<a href='/edital-{n}-2026.pdf'>Edital {n}/2026</a>" for n in range(4)) + "</body></html>"
PAGINA = "https://www.ufmg.br/prpq/editais/"


@pytest.mark.parametrize(
    "falha, html, erro, esperado",
    [
        ("a leitura da página devolveu 0 links", SEM_LINKS, "", "a página só carrega por JavaScript"),
        ("a leitura da página devolveu 0 links", COM_LINKS, "", "o código gerado não achou os editais da página"),
        ("verificação estática: import fora da lista: os", COM_LINKS, "", "o código gerado não passou na verificação de segurança"),
        ("a IA não devolveu código Python com extrair_links", COM_LINKS, "", "a IA não conseguiu escrever o código"),
        ("os testes gerados não passaram: x", COM_LINKS, "", "o código gerado não passou nos testes"),
        ("", "", "HTTPError: 403 Client Error", "a página pede login ou bloqueia o robô"),
        ("", "", "HTTPError: 401 Client Error", "a página pede login ou bloqueia o robô"),
        ("", "", "ConnectionError: fora do ar", "a página não abriu"),
    ],
)
def test_friendly_reason(falha, html, erro, esperado):
    assert esperado in generation_run.friendly_reason(falha, html, PAGINA, erro)


def test_attempts_are_counted_per_request_and_per_day():
    data = store.empty()
    pedido = store.add_pedido(data, "i1", store.TIPO_NOVA, store.ORIGEM_INDICACAO, PAGINA, "X", 1, date(2026, 12, 17))
    store.record_attempt(pedido, date(2026, 12, 16), "ontem")
    assert store.attempts_today(pedido, date(2026, 12, 17)) == 0
    store.record_attempt(pedido, date(2026, 12, 17), "hoje")
    assert store.attempts_today(pedido, date(2026, 12, 17)) == 1
    assert store.setting(store.ATTEMPTS_PER_DAY_ENV, {}) == 3
    assert store.setting(store.ATTEMPTS_PER_DAY_ENV, {store.ATTEMPTS_PER_DAY_ENV: "2"}) == 2
