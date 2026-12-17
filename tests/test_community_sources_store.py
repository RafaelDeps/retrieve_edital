"""Cadastro das fontes da comunidade (spec 015): arquivo, travas, estados e saúde."""

import json
from datetime import date, timedelta

import pytest

from src import community_sources_store as store

DAY0 = date(2026, 12, 10)
PAGE = "https://www.ufmg.br/prpq/editais/"


def add(data, page=PAGE, day=DAY0, pending=""):
    return store.add(data, page, "UFMG", 21, page + "edital.pdf", store.DISCOVERY_FORM, day, pending)


# ---- arquivo -----------------------------------------------------------------------


def test_missing_file_is_an_empty_registry(tmp_path):
    assert store.load(str(tmp_path / "nada.json")) == {}


@pytest.mark.parametrize("content", ["{quebrado", "[1, 2]", '{"x": 1}'])
def test_unreadable_registry_raises(tmp_path, content):
    path = tmp_path / "fontes.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(store.CommunitySourcesError):
        store.load(str(path))


def test_save_is_atomic_and_round_trips(tmp_path):
    path = tmp_path / "registry" / "fontes.json"
    data = {}
    add(data)
    store.save(data, str(path))
    assert store.load(str(path)) == data
    assert [p.name for p in path.parent.iterdir()] == ["fontes.json"]  # sem temporário esquecido
    assert json.loads(path.read_text(encoding="utf-8"))[PAGE]["estado"] == "ativa"


def test_save_failure_keeps_the_old_file(tmp_path):
    path = tmp_path / "fontes.json"
    store.save({}, str(path))
    with pytest.raises(TypeError):
        store.save({"x": {"y": object()}}, str(path))
    assert store.load(str(path)) == {}
    assert [p.name for p in tmp_path.iterdir()] == ["fontes.json"]


# ---- URLs ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "url, expected",
    [
        ("HTTPS://WWW.UFMG.BR/prpq/editais/#topo", "https://www.ufmg.br/prpq/editais/"),
        ("https://www.ufmg.br/prpq/editais//", "https://www.ufmg.br/prpq/editais/"),
        ("https://www.ufmg.br/prpq/editais/?o=aberto", "https://www.ufmg.br/prpq/editais/?o=aberto"),
        ("https://prppg.ufes.br", "https://prppg.ufes.br/"),
    ],
)
def test_canonical_page(url, expected):
    assert store.canonical_page(url) == expected


@pytest.mark.parametrize(
    "url, covered",
    [
        ("https://fapes.es.gov.br/edital-10-2026", True),
        ("https://www.fapes.es.gov.br/editais", True),
        ("https://www.finep.gov.br/chamadas-publicas", True),
        ("https://www.gov.br/cnpq/pt-br/chamadas", True),
        ("https://www.gov.br/capes/pt-br/editais", True),
        ("https://www.gov.br/mcti/pt-br/editais", True),  # fonte própria desde a spec 021
        ("https://www.gov.br/mme/pt-br/editais", False),
        ("https://prppg.ifes.edu.br/editais", True),
        ("https://ec.europa.eu/info/funding", True),
        ("https://prppg.ufes.br/editais", False),
        ("https://www.ufmg.br/prpq/editais/", False),
    ],
)
def test_is_covered(url, covered):
    assert store.is_covered(url) is covered


# ---- travas --------------------------------------------------------------------------


def test_creation_block_reasons():
    data = {}
    assert store.creation_block(data, "https://fapes.es.gov.br/editais", DAY0) == store.BLOCK_COVERED
    assert store.creation_block(data, "https://drive.google.com/drive/x", DAY0) == store.BLOCK_GENERIC
    add(data)
    assert store.creation_block(data, "https://www.ufmg.br/prpq/editais", DAY0) == store.BLOCK_DUPLICATE
    assert store.creation_block(data, "https://www.ufmg.br/prpq/chamadas-prpq/", DAY0) is None


def test_domain_cap(monkeypatch):
    monkeypatch.setenv(store.MAX_PER_DOMAIN_ENV, "2")
    data = {}
    add(data, "https://www.ufmg.br/a/")
    add(data, "https://www.ufmg.br/b/")
    assert store.creation_block(data, "https://www.ufmg.br/c/", DAY0) == store.BLOCK_DOMAIN_CAP
    store.disable(data, "https://www.ufmg.br/a/", "teste", DAY0)
    assert store.creation_block(data, "https://www.ufmg.br/c/", DAY0) is None


@pytest.mark.parametrize("days_later, blocked", [(0, True), (6, True), (7, False), (8, False)])
def test_weekly_window(monkeypatch, days_later, blocked):
    monkeypatch.setenv(store.MAX_NEW_PER_WEEK_ENV, "2")
    data = {}
    add(data, "https://a.edu.br/editais/")
    add(data, "https://b.edu.br/editais/")
    today = DAY0 + timedelta(days=days_later)
    reason = store.creation_block(data, "https://c.edu.br/editais/", today)
    assert (reason == store.BLOCK_WEEKLY_CAP) is blocked
    assert store.creation_block(data, "https://c.edu.br/editais/", today, check_weekly=False) is None


def test_pending_does_not_count_in_the_week(monkeypatch):
    monkeypatch.setenv(store.MAX_NEW_PER_WEEK_ENV, "1")
    data = {}
    add(data, "https://a.edu.br/editais/", pending=store.BLOCK_WEEKLY_CAP)
    assert store.creation_block(data, "https://c.edu.br/editais/", DAY0) is None
    store.activate(data, "https://a.edu.br/editais/", DAY0)
    assert store.creation_block(data, "https://c.edu.br/editais/", DAY0) == store.BLOCK_WEEKLY_CAP


# ---- estados -------------------------------------------------------------------------


def test_add_pending_and_activate():
    data = {}
    entry = add(data, pending=store.PENDING_AI)
    assert (entry["estado"], entry["ativada_em"], entry["motivo_pendencia"]) == ("pendente", "", "IA indisponível")
    assert store.pending(data) == [entry]
    store.activate(data, PAGE, DAY0 + timedelta(days=1))
    assert (entry["estado"], entry["ativada_em"], entry["motivo_pendencia"]) == ("ativa", "2026-12-11", "")


def test_active_is_ordered_by_last_read():
    data = {}
    add(data, "https://a.edu.br/editais/")["ultima_leitura_em"] = "2026-12-09"
    add(data, "https://b.edu.br/editais/")["ultima_leitura_em"] = "2026-12-08"
    add(data, "https://c.edu.br/editais/")
    assert [e["dominio"] for e in store.active(data)] == ["c.edu.br", "b.edu.br", "a.edu.br"]


# ---- saúde ---------------------------------------------------------------------------


def test_two_failures_on_the_same_day_count_once():
    data = {}
    add(data)
    store.record_read(data, PAGE, False, "sem links", DAY0, 14)
    store.record_read(data, PAGE, False, "sem links", DAY0, 14)
    assert data[PAGE]["dias_falha_seguidos"] == 1
    store.record_read(data, PAGE, False, "rede: ConnectionError", DAY0 + timedelta(days=1), 14)
    assert data[PAGE]["dias_falha_seguidos"] == 2
    assert data[PAGE]["ultimo_erro"] == "rede: ConnectionError"


def test_thirteen_plus_one_disables():
    data = {}
    entry = add(data)
    entry.update(dias_falha_seguidos=13, ultima_falha_em="2026-12-09")
    reason = store.record_read(data, PAGE, False, "rede: ConnectionError", DAY0, 14)
    assert reason == "14 dias seguidos com falha (rede: ConnectionError)"
    assert (entry["estado"], entry["desativada_em"], entry["dias_falha_seguidos"]) == ("desativada", "2026-12-10", 14)


def test_success_resets():
    data = {}
    entry = add(data)
    entry.update(dias_falha_seguidos=5, ultima_falha_em="2026-12-09", ultimo_erro="sem links")
    assert store.record_read(data, PAGE, True, "", DAY0, 14) is None
    assert (entry["dias_falha_seguidos"], entry["ultimo_erro"], entry["ultimo_sucesso_em"]) == (0, "", "2026-12-10")
    assert entry["ultima_leitura_em"] == "2026-12-10"


def test_manual_reactivation_starts_from_zero():
    data = {}
    entry = add(data)
    entry.update(dias_falha_seguidos=14, ultima_falha_em="2026-11-30", desativada_em="2026-11-30",
                 motivo_desativacao="14 dias seguidos com falha (sem links)", estado="ativa")
    assert store.record_read(data, PAGE, False, "sem links", DAY0, 14) is None
    assert (entry["dias_falha_seguidos"], entry["desativada_em"], entry["motivo_desativacao"]) == (1, "", "")


# ---- variáveis -------------------------------------------------------------------------


@pytest.mark.parametrize("value", ["abc", "0", "-3", " "])
def test_invalid_setting_uses_the_default(monkeypatch, value):
    monkeypatch.setenv(store.MAX_LINKS_PER_SOURCE_ENV, value)
    assert store.setting(store.MAX_LINKS_PER_SOURCE_ENV) == 5


def test_valid_setting(monkeypatch):
    monkeypatch.setenv(store.FAILURE_DAYS_ENV, "3")
    assert store.setting(store.FAILURE_DAYS_ENV) == 3


@pytest.mark.parametrize("value, enabled", [(None, True), ("1", True), ("0", False), ("off", False)])
def test_browser_switch(monkeypatch, value, enabled):
    if value is None:
        monkeypatch.delenv(store.BROWSER_ENV, raising=False)
    else:
        monkeypatch.setenv(store.BROWSER_ENV, value)
    assert store.browser_enabled() is enabled


# ---- spec 018: formulário de fonte -----------------------------------------------------------


def test_new_fields_with_defaults():
    entry = add({})
    assert entry["origem"] == store.ORIGIN_INDICATION and entry["tipo_oferta"] == [] and entry["aviso_desativacao_em"] == ""


def test_form_source_origin():
    entry = store.add({}, PAGE, "UFMG", 50, "", store.DISCOVERY_FORM, DAY0, origem=store.ORIGIN_FORM_SOURCE, tipo_oferta=["Inovação"])
    assert entry["origem"] == "formulario_fonte" and entry["tipo_oferta"] == ["Inovação"]


def test_disabled_page_is_free_for_the_form():
    data = {}
    add(data)
    store.disable(data, PAGE, "14 dias seguidos com falha (rede: x)", DAY0)
    assert store.creation_block(data, PAGE, DAY0) == store.BLOCK_DUPLICATE
    assert store.creation_block(data, "https://ufmg.br/prpq/editais", DAY0, allow_disabled=True) is None


def test_active_page_is_still_a_duplicate_for_the_form():
    data = {}
    add(data)
    assert store.creation_block(data, PAGE, DAY0, allow_disabled=True) == store.BLOCK_DUPLICATE


def test_reactivate_resets_health_and_alert():
    data = {}
    add(data)
    data[PAGE].update(dias_falha_seguidos=14, ultimo_erro="rede: x", aviso_desativacao_em="2026-12-20")
    store.disable(data, PAGE, "14 dias", DAY0)
    entry = store.reactivate(data, PAGE, 77, DAY0 + timedelta(days=30))
    assert entry["estado"] == store.STATE_ACTIVE and entry["issue"] == 77
    assert entry["dias_falha_seguidos"] == 0 and entry["aviso_desativacao_em"] == "" and entry["desativada_em"] == ""
    assert entry["origem"] == store.ORIGIN_FORM_SOURCE


def test_max_forms_setting():
    assert store.setting(store.MAX_FORMS_ENV, {}) == 5
