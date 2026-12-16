"""Índice do que a comunidade acrescentou ao acervo (spec 017)."""

from datetime import date

import pytest

from src import community_complements_store as store

TODAY = date(2026, 12, 16)


def test_missing_file_is_empty(tmp_path):
    assert store.load(str(tmp_path / "x.json")) == store.empty()


def test_unreadable_file_raises(tmp_path):
    path = tmp_path / "x.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(store.ComplementsStoreError):
        store.load(str(path))


def test_roundtrip(tmp_path):
    path = str(tmp_path / "registry" / "complementos_comunidade.json")
    data = store.empty()
    store.record_duplicate(data, "https://u.br/a", "https://cnpq/38", "cnpq", TODAY)
    store.save(data, path)
    assert store.load(path)["duplicatas"]["https://u.br/a"]["fonte"] == "cnpq"


def test_active_duplicates_drop_when_original_leaves():
    data = store.empty()
    store.record_duplicate(data, "https://u.br/a", "https://cnpq/38", "cnpq", TODAY)
    store.record_duplicate(data, "https://u.br/b", "https://capes/22", "capes", TODAY)
    assert store.active_duplicates(data, {"https://cnpq/38"}) == {"https://u.br/a"}
    assert list(data["duplicatas"]) == ["https://u.br/a"]


def test_pending_expiry(monkeypatch):
    data = store.empty()
    store.add_pending(data, "https://u.br/ret", {"numero": 3, "ano": 2026}, date(2025, 12, 1))
    store.add_pending(data, "https://u.br/ret2", {"numero": 4, "ano": 2026}, date(2026, 12, 1))
    assert store.pending_links(data) == {"https://u.br/ret", "https://u.br/ret2"}
    assert store.expired_pending(data, TODAY) == ["https://u.br/ret"]
    monkeypatch.setenv(store.PENDING_TTL_ENV, "10")
    assert sorted(store.expired_pending(data, TODAY)) == ["https://u.br/ret", "https://u.br/ret2"]


def test_upsert_complement_without_repetition():
    data = store.empty()
    anexo = {"titulo": "Retificação 1", "link": "https://f/ret1.pdf", "tipo": "pdf"}
    store.upsert_complement(data, "https://finep/1", "finep", TODAY, "https://u.br/ret", [anexo], {"data_encerramento": "2027-03-20"})
    entry = store.upsert_complement(data, "https://finep/1", "finep", TODAY, "https://u.br/ret", [anexo], completados={"publico_alvo": ["a"]})
    assert len(entry["anexos"]) == 1 and entry["origens"] == ["https://u.br/ret"]
    assert entry["alterados"] == {"data_encerramento": "2027-03-20"} and entry["completados"] == {"publico_alvo": ["a"]}
    assert not store.is_empty_complement(entry)


def test_reply_queue():
    data = store.empty()
    store.queue_reply(data, 41, "✅ Juntado")
    assert store.take_replies(data) == [{"issue": 41, "texto": "✅ Juntado"}]
    assert store.take_replies(data) == []
