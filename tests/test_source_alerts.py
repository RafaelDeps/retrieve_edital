"""Aviso de fonte desativada e resumo das fontes (spec 018)."""

import json
from datetime import date
from types import SimpleNamespace

import pytest
import requests

from src import community_sources_store as store
from src.components.sources.github_issues import CollectorIssuesClient
from src.flows.source_health import (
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
    data = {}
    store.add(data, PAGE, "UFMG – PRPq", 21, "", store.DISCOVERY_FORM, date(2026, 11, 1))
    data[PAGE].update(dias_falha_seguidos=14, ultimo_erro="rede: ConnectionError", ultimo_sucesso_em="2026-12-01")
    store.disable(data, PAGE, "14 dias seguidos com falha (rede: ConnectionError)", DAY)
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
    assert alert_disabled_sources(data, client, DAY) == 1
    title, body, labels = client.created[0]
    assert title == "Fonte da comunidade desativada: www.ufmg.br" and labels == ["fonte-desativada"]
    assert PAGE in body and "14" in body and "rede: ConnectionError" in body and "reativar" in body
    assert data[PAGE]["aviso_desativacao_em"] == "2026-12-16"
    assert alert_disabled_sources(data, client, DAY) == 0 and len(client.created) == 1


def test_failed_alert_is_retried(caplog):
    data = disabled_registry()
    assert alert_disabled_sources(data, Client(fail=True), DAY) == 0
    assert data[PAGE]["aviso_desativacao_em"] == "" and "não enviado" in caplog.text
    assert alert_disabled_sources(data, Client(), DAY) == 1


def test_no_token_logs(caplog):
    client = Client()
    client.can_write = False
    assert alert_disabled_sources(disabled_registry(), client, DAY) == 0
    assert "sem GITHUB_TOKEN" in caplog.text


# ---- resumo ------------------------------------------------------------------------------------


def test_summary_table(tmp_path):
    data = disabled_registry()
    store.add(data, "https://fapemig.br/chamadas/", "FAPEMIG", None, "", store.DISCOVERY_FORM, DAY)
    data["https://fapemig.br/chamadas/"].update(dias_falha_seguidos=5, ultimo_sucesso_em="2026-12-10")
    output = tmp_path / "output"
    output.mkdir()
    for i in range(2):
        (output / f"e{i}.json").write_text(json.dumps({"fonte_comunidade": {"pagina_editais": "https://fapemig.br/chamadas"}}), encoding="utf-8")
    table = sources_summary(data, str(output), str(tmp_path / "arquivo"))
    lines = [line for line in table.splitlines() if line.startswith("| ") and "Instituição" not in line and ":--" not in line]
    assert lines[0] == "| FAPEMIG | https://fapemig.br/chamadas/ | ativa | 2026-12-10 | 5 | 2 |"
    assert lines[1].startswith("| UFMG – PRPq | https://www.ufmg.br/prpq/editais/ | desativada (14 dias") and lines[1].endswith("| 14 | 0 |")


def test_empty_summary(tmp_path):
    assert EMPTY_SUMMARY in sources_summary({}, str(tmp_path), str(tmp_path))


def test_publish_summary(tmp_path, caplog):
    caplog.set_level("INFO")
    path = tmp_path / "summary.md"
    publish_summary("### Fontes", {"GITHUB_STEP_SUMMARY": str(path)})
    publish_summary("### Fontes", {})
    assert path.read_text(encoding="utf-8").count("### Fontes") == 1
    assert caplog.text.count("### Fontes") == 2
