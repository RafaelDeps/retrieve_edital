"""Fluxo contínuo só com o documento oficial (spec 023, US2), pelo fluxo dos scrapers indicados."""

import json
import re
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from src import processed_store, rejection_store
from src.components.sources.edital_page_reader import FetchedLink
from tests.pdf_builder import text_pdf
from tests.step_defs import test_fontes_indicadas as base

scenarios("../../docs/features/fluxo_continuo_oficial.feature")

NOTICIA = (Path(__file__).resolve().parents[1] / "fixtures" / "fontes_comunidade" / "noticia.html").read_text(encoding="utf-8")


@pytest.fixture
def env(tmp_path, monkeypatch, caplog):
    caplog.set_level("INFO")
    return base.Env(tmp_path, monkeypatch, caplog)


@given("the portal collection has the real editais of the fixture")
def collection(env):
    base.collection(env)


@given(parsers.parse('an approved scraper for the page "{page}"'))
def scraper(env, page):
    base.approved_scraper(env, page)


@given(parsers.parse('the page lists "{title}"'))
def lists(env, title):
    base.page_lists(env, title)


@given(parsers.parse('the page lists the real UFMG news "{title}"'))
def lists_real_news(env, title):
    n = env.add_page(title)
    _, url = env.items[-1]
    html = re.sub(r"(<body[^>]*>)", rf"\1<p>CHAVE-{n}</p>", NOTICIA, count=1)
    env.urls[url] = FetchedLink(html=html, title=title, final_url=url)


@given(parsers.parse('the page lists the official PDF "{title}"'))
def lists_pdf(env, title):
    n = env.add_page(title)
    _, url = env.items[-1]
    env.urls[url] = FetchedLink(content=text_pdf(f"CHAVE-{n} {title}. Apoio a projetos de pesquisa. Inscrições abertas."), final_url=url)


@given(parsers.parse('the AI reads it as "{nome}" from "{orgao}" until {prazo}'))
def reads(env, nome, orgao, prazo):
    base.ai_reads(env, nome, orgao, prazo)


@given(parsers.parse('the AI reads it as "{nome}" from "{orgao}" without a deadline'))
def reads_no_deadline(env, nome, orgao):
    env.ai.answers[len(env.items)] = base.answer(nome, orgao, "")


@given("the link of the item does not open")
def link_down(env):
    _, url = env.items[0]
    del env.urls[url]


@given("a card was published from that item as continuous flow and a re-read was requested")
def stale_card(env):
    title, url = env.items[0]
    env.output.mkdir(parents=True, exist_ok=True)
    card = {"nome": "CHAMADA CNPq Nº 35/2026", "link": url, "fonte_key": "instituto_exemplo", "status": "aberto",
            "modalidade": "fluxo-contínuo", "data_encerramento": "", "descrição": "x", "orgão_fomento": "CNPq"}
    (env.output / "chamada_cnpq_35_2026.json").write_text(json.dumps(card, ensure_ascii=False), encoding="utf-8")
    env.initial.add("chamada_cnpq_35_2026.json")
    processed_store.add_many("indicadas", [url], path=env.index)
    keys = env.tmp / "reextrair.txt"
    keys.write_text(url + "\n", encoding="utf-8")
    env.monkeypatch.setenv(processed_store.REEXTRACT_KEYS_ENV, str(keys))


@when(parsers.parse("the indicated sources flow runs on {day}"))
def runs(env, day):
    base.run_one(env, day)


@when("the link of the item now serves the official PDF")
def now_pdf(env):
    n = len(env.items)
    title, url = env.items[0]
    env.urls[url] = FetchedLink(content=text_pdf(f"CHAVE-{n} {title}. Apoio a projetos de pesquisa."), final_url=url)


@then("no new edital was published")
def nothing_new(env):
    base.nothing_new(env)


@then(parsers.parse("{count:d} new edital was published"))
def new_count(env, count):
    base.new_count(env, count)


@then(parsers.parse('the log says "{text}"'))
def log_says(env, text):
    base.log_says(env, text)


@then(parsers.parse('the link of the item is refused with "{reason}"'))
def refused(env, reason):
    _, url = env.items[0]
    assert rejection_store._load(env.rejected).get("indicadas", {}).get(url, {}).get("motivo") == reason


@then(parsers.parse('the new edital has the modality "{modalidade}"'))
def has_modality(env, modalidade):
    assert json.loads(env.new_files()[0].read_text(encoding="utf-8"))["modalidade"] == modalidade


@then("the new edital has no modality")
def no_modality(env):
    assert (json.loads(env.new_files()[0].read_text(encoding="utf-8")).get("modalidade") or "") == ""


@then("the card of that item is no longer in the collection")
def card_gone(env):
    assert not (env.output / "chamada_cnpq_35_2026.json").exists()
