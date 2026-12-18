"""Aviso de fonte desativada, resumo e saúde das fontes indicadas (specs 018 e 022)."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
import requests

from src import indicadas_store as store
from src.components.sources.github_issues import CollectorIssuesClient
from src.flows.source_health import (
    EMPTY_REQUESTS,
    EMPTY_SUMMARY,
    alert_disabled_sources,
    publish_summary,
    sources_summary,
)

DAY = date(2026, 12, 16)
PAGE = "https://www.ufmg.br/prpq/editais/"


class Client:
    can_write = True

    def __init__(self, fail=False):
        self.created, self.fail = [], fail

    def create_issue(self, title, body, labels):
        if self.fail:
            raise requests.HTTPError("abrir issue de aviso: HTTP 403")
        self.created.append((title, body, labels))
        return len(self.created)


def disabled_registry():
    data = store.empty()
    fonte = store.add_fonte(data, "ufmg_prpq", PAGE, "hash", date(2026, 11, 1))
    fonte.update(instituicao="UFMG – PRPq", dias_sem_leitura=14, ultimo_erro="sem links", ultima_leitura_em="2026-12-01")
    store.disable(data, "ufmg_prpq", "14 dias seguidos sem ler editais (sem links)", DAY)
    store.enqueue_correction(data, "ufmg_prpq", DAY, "14 dias sem leitura")
    return data


# ---- cliente do coletor ------------------------------------------------------------------


def test_collector_client_posts_issue(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "t")
    calls = []

    def post(url, json, headers, timeout):
        calls.append((url, json, headers["Authorization"]))
        return SimpleNamespace(status_code=201, json=lambda: {"number": 9})

    client = CollectorIssuesClient(repo="RafaelDeps/retrieve_edital", session=SimpleNamespace(post=post))
    assert client.can_write and client.create_issue("T", "B", ["fonte-desativada"]) == 9
    assert calls[0][0].endswith("/repos/RafaelDeps/retrieve_edital/issues") and calls[0][2] == "Bearer t"


def test_collector_client_error_shows_only_the_code(monkeypatch):
    monkeypatch.setenv("GITHUB_TOKEN", "segredo")
    session = SimpleNamespace(post=lambda *a, **k: SimpleNamespace(status_code=403, json=lambda: {}))
    with pytest.raises(requests.HTTPError) as error:
        CollectorIssuesClient(session=session).create_issue("T", "B", [])
    assert "403" in str(error.value) and "segredo" not in str(error.value)


# ---- aviso -----------------------------------------------------------------------------------


def test_alert_once_per_disabling():
    data, client = disabled_registry(), Client()
    assert alert_disabled_sources(data["fontes"], client, DAY) == 1
    title, body, labels = client.created[0]
    assert title == "Fonte indicada desativada: www.ufmg.br" and labels == ["fonte-desativada"]
    assert PAGE in body and "14" in body and "sem links" in body and "PR de correção" in body
    assert "cufmg_prpq-1" in body
    assert data["fontes"]["ufmg_prpq"]["aviso_desativacao_em"] == "2026-12-16"
    assert alert_disabled_sources(data["fontes"], client, DAY) == 0 and len(client.created) == 1


def test_failed_alert_is_retried(caplog):
    data = disabled_registry()
    assert alert_disabled_sources(data["fontes"], Client(fail=True), DAY) == 0
    assert data["fontes"]["ufmg_prpq"]["aviso_desativacao_em"] is None and "não enviado" in caplog.text
    assert alert_disabled_sources(data["fontes"], Client(), DAY) == 1


def test_no_token_logs(caplog):
    client = Client()
    client.can_write = False
    assert alert_disabled_sources(disabled_registry()["fontes"], client, DAY) == 0
    assert "sem GITHUB_TOKEN" in caplog.text


def test_an_active_source_gets_no_alert():
    data = store.empty()
    store.add_fonte(data, "a_site", PAGE, "h", DAY)
    assert alert_disabled_sources(data["fontes"], Client(), DAY) == 0


# ---- resumo ------------------------------------------------------------------------------------


def test_summary_tables(tmp_path):
    data = disabled_registry()
    other = store.add_fonte(data, "fapemig", "https://fapemig.br/chamadas/", "h", DAY)
    other.update(instituicao="FAPEMIG", dias_sem_leitura=5, ultima_leitura_em="2026-12-10")
    output = tmp_path / "output"
    output.mkdir()
    for i in range(2):
        (output / f"e{i}.json").write_text(
            json.dumps({"fonte_comunidade": {"pagina_editais": "https://fapemig.br/chamadas"}}), encoding="utf-8")
    store.add_pedido(data, "i50", store.TIPO_NOVA, store.ORIGEM_INDICACAO, "https://x.org/e/", "X", 50, DAY, motivo="teto de PRs abertos")
    table = sources_summary(data, str(output), str(tmp_path / "arquivo"))
    lines = [line for line in table.splitlines() if line.startswith("| ")]
    assert "| FAPEMIG | https://fapemig.br/chamadas/ | ativa | 2026-12-10 | 5 | 2 |" in lines
    ufmg = next(line for line in lines if line.startswith("| UFMG"))
    assert "desativada (14 dias seguidos sem ler editais" in ufmg and ufmg.endswith("| 14 | 0 |")
    assert any(line.startswith("| i50 | nova | https://x.org/e/ | pendente | teto de PRs abertos | — |") for line in lines)
    assert any(line.startswith("| cufmg_prpq-1 | correcao") for line in lines)
    assert "Total por estado: pendente 2" in table


def test_empty_summary(tmp_path):
    table = sources_summary(store.empty(), str(tmp_path), str(tmp_path))
    assert EMPTY_SUMMARY in table and EMPTY_REQUESTS in table


def test_publish_summary(tmp_path, caplog):
    caplog.set_level("INFO")
    path = tmp_path / "summary.md"
    publish_summary("### Fontes", {"GITHUB_STEP_SUMMARY": str(path)})
    publish_summary("### Fontes", {})
    assert path.read_text(encoding="utf-8").count("### Fontes") == 1
    assert caplog.text.count("### Fontes") == 2


# ---- saúde das fontes (estado) --------------------------------------------------------------------


def test_read_with_links_resets_the_count_even_if_all_are_known():
    data = store.empty()
    store.add_fonte(data, "a_site", PAGE, "h", DAY)["dias_sem_leitura"] = 6
    assert store.record_read(data, "a_site", True, "", DAY, 14) is False
    assert data["fontes"]["a_site"]["dias_sem_leitura"] == 0 and data["fontes"]["a_site"]["ultima_leitura_em"] == "2026-12-16"


def test_network_errors_do_not_count_but_empty_and_scraper_errors_do():
    data = store.empty()
    store.add_fonte(data, "a_site", PAGE, "h", DAY)
    assert store.record_read(data, "a_site", False, "rede: HTTP 503", DAY, 2) is False
    assert data["fontes"]["a_site"]["dias_sem_leitura"] == 0 and data["fontes"]["a_site"]["ultimo_erro"] == "rede: HTTP 503"
    assert store.record_read(data, "a_site", False, store.ERROR_EMPTY, DAY, 2) is False
    assert store.record_read(data, "a_site", False, "erro do scraper: x", DAY, 2) is True


def test_a_source_that_did_not_have_its_turn_keeps_its_place_in_the_queue():
    data = store.empty()
    store.add_fonte(data, "a_site", PAGE, "h", DAY)["ultima_leitura_em"] = "2026-12-01"
    store.record_read(data, "a_site", True, "", DAY, 14, had_turn=False)
    assert data["fontes"]["a_site"]["ultima_leitura_em"] == "2026-12-01"


def test_only_one_correction_is_open_per_source():
    data = disabled_registry()
    assert store.enqueue_correction(data, "ufmg_prpq", DAY, "de novo") is None
    data["pedidos"]["cufmg_prpq-1"]["estado"] = store.NAO_SUPORTADO
    second = store.enqueue_correction(data, "ufmg_prpq", DAY, "outra")
    assert second["id"] == "cufmg_prpq-2" and data["fontes"]["ufmg_prpq"]["pedido_correcao"] == "cufmg_prpq-2"


def test_reactivation_resets_the_source():
    data = disabled_registry()
    store.reactivate(data, "ufmg_prpq", "novo-hash", DAY)
    fonte = data["fontes"]["ufmg_prpq"]
    assert fonte["estado"] == store.FONTE_ATIVA and fonte["dias_sem_leitura"] == 0 and fonte["codigo_hash"] == "novo-hash"
    assert fonte["desativada_em"] is None and fonte["pedido_correcao"] is None
