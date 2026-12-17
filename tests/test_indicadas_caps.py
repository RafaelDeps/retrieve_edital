"""Tetos da geração (spec 022, US4): vêm de variáveis de ambiente com padrão seguro e valem na execução."""

from datetime import date
from pathlib import Path

from src import indicadas_store as store
from src.indicadas import generation_run
from tests.fakes.fake_scraper_ai import FakeScraperAI
from tests.step_defs.test_geracao_fontes import EXEMPLO, Env, bloco

TODAY = date(2026, 12, 17)


def _env(tmp_path, pages=1):
    env = Env(tmp_path)
    for n in range(pages):
        page = f"https://www.ufmg.br/prpq/pagina{n}/"
        env.pages[page] = env.pages["https://www.ufmg.br/prpq/editais/"]
        env.add_request(page, 40 + n)
    return env


def test_defaults_follow_research_r9():
    assert [store.setting(name, {}) for name in (store.MAX_PRS_OPEN_ENV, store.MAX_PRS_WEEK_ENV, store.MAX_PER_RUN_ENV,
                                                  store.ATTEMPTS_PER_DAY_ENV, store.DAYS_WITHOUT_READING_ENV,
                                                  store.REPORT_MAX_ENV)] == [5, 3, 2, 3, 14, 3]


def test_the_open_pr_ceiling_is_configurable(tmp_path):
    env = _env(tmp_path)
    env.prs.open = 2
    env.environ = {store.MAX_PRS_OPEN_ENV: "2"}
    env.generate()
    assert env.ai.calls == 0 and env.summary.pending == {"i40": generation_run.REASON_OPEN_PRS}


def test_each_generated_scraper_counts_against_the_ceilings_within_the_same_run(tmp_path):
    env = _env(tmp_path, pages=2)
    env.ai = FakeScraperAI([bloco(EXEMPLO.replace("exemplo_instituto", "site_a")), bloco(EXEMPLO.replace("exemplo_instituto", "site_b"))])
    env.prs.open = 4
    env.generate()
    assert env.summary.generated == 1
    assert env.summary.pending == {"i41": generation_run.REASON_OPEN_PRS}


def test_the_weekly_limit_is_checked_after_the_open_ceiling(tmp_path):
    env = _env(tmp_path)
    env.prs.week = 3
    env.generate()
    assert env.summary.pending == {"i40": generation_run.REASON_WEEK}


def test_a_failed_listing_changes_nothing(tmp_path):
    env = _env(tmp_path)
    env.prs.fail_listing = True
    env.generate()
    pedido = env.data()["pedidos"]["i40"]
    assert env.ai.calls == 0 and pedido["estado"] == store.PENDENTE and pedido["tentativas"] == []


def test_a_request_stuck_generating_returns_to_the_queue_the_next_day(tmp_path):
    env = _env(tmp_path)
    data = env.data()
    store.transition(data, "i40", store.GERANDO, TODAY)
    store.save(data, env.registry)
    env.today = date(2026, 12, 18)
    env.prs.week = 3  # impede nova geração; só queremos ver o estado depois da liberação
    env.generate()
    assert env.data()["pedidos"]["i40"]["estado"] == store.PENDENTE
