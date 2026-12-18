"""Registro de pedidos e fontes indicadas (spec 022): arquivo, estados, travas sem IA, limites."""

import json
from datetime import date

import pytest

from src import indicadas_store as store

TODAY = date(2026, 12, 17)
PAGE = "https://www.ufmg.br/prpq/editais/"


def _pedido(data, issue=10, page=PAGE, **kw):
    return store.add_pedido(
        data, store.pedido_id(issue=issue), store.TIPO_NOVA, kw.pop("origem", store.ORIGEM_INDICACAO),
        page, kw.pop("instituicao", "UFMG"), issue, TODAY, **kw
    )


# ---- arquivo -------------------------------------------------------------------------------------


def test_missing_file_is_an_empty_registry(tmp_path):
    assert store.load(str(tmp_path / "nao_existe.json")) == {"versao": 1, "pedidos": {}, "fontes": {}}


def test_unreadable_file_raises_and_is_not_rewritten(tmp_path):
    path = tmp_path / "fontes_indicadas.json"
    path.write_text("{isto não é json", encoding="utf-8")
    with pytest.raises(store.IndicadasStoreError):
        store.load(str(path))
    assert path.read_text(encoding="utf-8") == "{isto não é json"


@pytest.mark.parametrize("conteudo", ['[]', '{"versao": 1, "pedidos": [], "fontes": {}}', '{"pedidos": {}}'])
def test_wrong_shape_raises(tmp_path, conteudo):
    path = tmp_path / "f.json"
    path.write_text(conteudo, encoding="utf-8")
    with pytest.raises(store.IndicadasStoreError):
        store.load(str(path))


def test_save_is_atomic_and_round_trips(tmp_path):
    path = str(tmp_path / "pasta" / "f.json")
    data = store.load(path)
    _pedido(data)
    store.save(data, path)
    assert store.load(path)["pedidos"]["i10"]["pagina"] == PAGE
    assert [p.name for p in (tmp_path / "pasta").iterdir()] == ["f.json"]


# ---- pedidos e estados --------------------------------------------------------------------------


def test_new_request_follows_the_data_model():
    data = store.load("/nao/existe.json")
    pedido = _pedido(data)
    assert pedido["id"] == "i10" and pedido["tipo"] == "nova" and pedido["origem"] == "indicacao"
    assert pedido["estado"] == store.PENDENTE and pedido["tentativas"] == [] and pedido["pr"] is None
    assert pedido["identidade"] == store.page_identity(PAGE)
    assert pedido["criado_em"] == "2026-12-17"


def test_the_same_request_is_not_added_twice():
    data = store.load("/nao/existe.json")
    primeiro = _pedido(data)
    segundo = _pedido(data)
    assert primeiro is segundo and len(data["pedidos"]) == 1


def test_correction_id():
    assert store.pedido_id(fonte_key="fapesc", n=2) == "cfapesc-2"


@pytest.mark.parametrize(
    "de, para",
    [
        (store.PENDENTE, store.GERANDO), (store.PENDENTE, store.NAO_SUPORTADO), (store.PENDENTE, store.BARRADO),
        (store.GERANDO, store.PR_ABERTO), (store.GERANDO, store.PENDENTE),
        (store.PR_ABERTO, store.APROVADO), (store.PR_ABERTO, store.FECHADO_SEM_MERGE),
    ],
)
def test_allowed_transitions(de, para):
    data = store.load("/nao/existe.json")
    pedido = _pedido(data)
    pedido["estado"] = de
    store.transition(data, "i10", para, TODAY, "motivo")
    assert pedido["estado"] == para and pedido["motivo"] == "motivo" and pedido["atualizado_em"] == "2026-12-17"


@pytest.mark.parametrize(
    "de, para",
    [
        (store.APROVADO, store.PENDENTE), (store.NAO_SUPORTADO, store.GERANDO), (store.BARRADO, store.PENDENTE),
        (store.PR_ABERTO, store.PENDENTE), (store.PENDENTE, store.APROVADO), (store.FECHADO_SEM_MERGE, store.PR_ABERTO),
    ],
)
def test_forbidden_transitions(de, para):
    data = store.load("/nao/existe.json")
    _pedido(data)["estado"] = de
    with pytest.raises(store.IndicadasStoreError):
        store.transition(data, "i10", para, TODAY)


def test_attempts_are_counted_per_day():
    data = store.load("/nao/existe.json")
    pedido = _pedido(data)
    assert store.attempts_today(pedido, TODAY) == 0
    store.record_attempt(pedido, TODAY, "teste falhou")
    store.record_attempt(pedido, TODAY, "zero links")
    store.record_attempt(pedido, date(2026, 12, 16), "ontem")
    assert store.attempts_today(pedido, TODAY) == 2
    assert pedido["tentativas"][1] == {"dia": "2026-12-17", "n": 2, "falha": "zero links"}


# ---- identidade da página -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "outra",
    ["https://ufmg.br/prpq/editais", "http://www.ufmg.br/prpq/editais/", "https://WWW.UFMG.BR/prpq/editais//"],
)
def test_page_identity_ignores_www_scheme_and_trailing_slash(outra):
    assert store.page_identity(outra) == store.page_identity(PAGE)


# ---- travas sem IA ------------------------------------------------------------------------------


def test_covered_domain_is_blocked_before_any_ai():
    data = store.load("/nao/existe.json")
    assert store.creation_block(data, "https://www.gov.br/cnpq/pt-br/chamadas") == store.BLOCK_COVERED
    assert store.creation_block(data, "https://www.gov.br/mcti/pt-br/editais") == store.BLOCK_COVERED
    assert store.creation_block(data, "https://www.gov.br/inma/pt-br/editais") is None


def test_generic_host_is_blocked():
    data = store.load("/nao/existe.json")
    assert store.creation_block(data, "https://drive.google.com/file/d/1/view") == store.BLOCK_GENERIC


def test_duplicate_request_and_existing_scraper_are_blocked():
    data = store.load("/nao/existe.json")
    _pedido(data)
    assert store.creation_block(data, "https://ufmg.br/prpq/editais") == store.BLOCK_DUPLICATE
    data["pedidos"].clear()
    data["fontes"]["ufmg_prpq"] = {"pagina": PAGE, "estado": store.FONTE_ATIVA}
    assert store.creation_block(data, PAGE) == store.BLOCK_DUPLICATE


@pytest.mark.parametrize("estado", [store.NAO_SUPORTADO, store.FECHADO_SEM_MERGE, store.BARRADO])
def test_finished_unsuccessful_requests_do_not_block_a_new_one(estado):
    data = store.load("/nao/existe.json")
    _pedido(data)["estado"] = estado
    assert store.creation_block(data, PAGE) is None


def test_pages_of_approved_scrapers_count_as_covered_for_other_pages_of_the_same_host_only_by_identity():
    data = store.load("/nao/existe.json")
    data["fontes"]["a"] = {"pagina": PAGE, "estado": store.FONTE_DESATIVADA}
    # desativada ainda é a mesma fonte: a correção cuida dela, uma indicação nova não cria outra
    assert store.creation_block(data, PAGE) == store.BLOCK_DUPLICATE
    assert store.creation_block(data, "https://www.ufmg.br/prpq/outra/") is None


# ---- fila e limites -----------------------------------------------------------------------------


def test_queue_is_in_arrival_order_and_only_pending():
    data = store.load("/nao/existe.json")
    for issue, dia in ((12, date(2026, 12, 15)), (11, date(2026, 12, 14)), (13, date(2026, 12, 15))):
        store.add_pedido(data, f"i{issue}", store.TIPO_NOVA, store.ORIGEM_INDICACAO,
                         f"https://site{issue}.org/editais", "X", issue, dia)
    data["pedidos"]["i13"]["estado"] = store.PR_ABERTO
    assert [p["id"] for p in store.pending(data)] == ["i11", "i12"]


def test_settings_have_safe_defaults_and_ignore_invalid_values():
    assert store.setting(store.MAX_PRS_OPEN_ENV, {}) == 5
    assert store.setting(store.MAX_PRS_WEEK_ENV, {}) == 3
    assert store.setting(store.ATTEMPTS_PER_DAY_ENV, {}) == 3
    assert store.setting(store.DAYS_WITHOUT_READING_ENV, {}) == 14
    assert store.setting(store.MAX_PRS_WEEK_ENV, {store.MAX_PRS_WEEK_ENV: "7"}) == 7
    assert store.setting(store.MAX_PRS_WEEK_ENV, {store.MAX_PRS_WEEK_ENV: "abc"}) == 3
    assert store.setting(store.MAX_PRS_WEEK_ENV, {store.MAX_PRS_WEEK_ENV: "0"}) == 3


@pytest.mark.parametrize("valor, esperado", [("0", False), ("false", False), ("1", True), ("", True)])
def test_browser_switch(valor, esperado):
    assert store.browser_enabled({store.BROWSER_ENV: valor}) is esperado
