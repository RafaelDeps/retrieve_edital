"""Repetidos dentro do mesmo lote (spec 023, US1) pelo fluxo dos scrapers indicados, com o acervo real."""

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from tests.step_defs import test_fontes_indicadas as base

scenarios("../../docs/features/repetidos_no_lote.feature")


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


@given(parsers.parse('the AI reads it as "{nome}" from "{orgao}" until {prazo}'))
def reads(env, nome, orgao, prazo):
    base.ai_reads(env, nome, orgao, prazo)


@when(parsers.parse("the indicated sources flow runs on {day}"))
def runs(env, day):
    base.run_one(env, day)


@then(parsers.parse("{count:d} new edital was published"))
@then(parsers.parse("{count:d} new editais were published"))
def new_count(env, count):
    base.new_count(env, count)


@then(parsers.parse('the log says "{text}"'))
def log_says(env, text):
    base.log_says(env, text)


@then(parsers.parse("the AI read {count:d} documents in total"))
def ai_total(env, count):
    assert len(env.ai.calls) == count
