"""Acréscimos da spec 018 em discover_listing: teto de confirmações, contagem e página fora do ar."""

from pathlib import Path

import requests

from src.components.sources.listing_discovery import discover_listing

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "fontes_comunidade"
LISTA = "https://www.ufmg.br/prpq/editais/"
HOME = "https://www.ufmg.br/prpq/"


class AI:
    def __init__(self, answer=True):
        self.answer, self.calls = answer, 0

    def confirm_listing_page(self, url, title, texts):
        self.calls += 1
        return {"e_lista_de_editais": self.answer, "motivo": "" if self.answer else "notícia"}


def pages(mapping):
    def fetch(url):
        if url not in mapping:
            raise requests.ConnectionError("fora do ar")
        return (FIXTURES / mapping[url]).read_text(encoding="utf-8")
    return fetch


def test_confirmed_page_counts_one_confirmation():
    found = discover_listing("", LISTA, pages({LISTA: "lista_simples.html"}), AI())
    assert found.page == LISTA and found.confirmations == 1 and not found.unreachable


def test_zero_confirmations_left_calls_no_ai():
    ai = AI()
    found = discover_listing("", LISTA, pages({LISTA: "lista_simples.html"}), ai, max_confirmations=0)
    assert found.page is None and ai.calls == 0 and found.confirmations == 0


def test_unreachable_page():
    found = discover_listing("", LISTA, pages({}), AI())
    assert found.page is None and found.unreachable


def test_refused_page_is_not_unreachable():
    found = discover_listing("", LISTA, pages({LISTA: "lista_simples.html"}), AI(answer=False))
    assert found.page is None and not found.unreachable and found.confirmations == 1
