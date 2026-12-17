"""Validade da recusa e retirada do card antigo para o novo motivo (spec 023, US2)."""

from src import rejection_store
from src.components.transforms.extraction_prompts import SUPPORTING_DOCUMENT_REASON
from src.components.transforms.publication_rules import REASON_NO_OFFICIAL_DOCUMENT
from src.flows import common
from src.flows.common import FlowSpec


class Sink:
    def __init__(self):
        self.remove, self.close = None, None

    def retire_links(self, remove=(), close=()):
        self.remove, self.close = set(remove), set(close)
        return len(self.remove), len(self.close)


def test_the_new_reason_uses_the_short_error_ttl(monkeypatch):
    calls = []
    monkeypatch.setattr(rejection_store, "record", lambda key, entries, ttl_days=None, **kw: calls.append((dict(entries), ttl_days)))
    monkeypatch.setenv("TRANSFORM_ERROR_TTL_DAYS", "3")
    common.record_transform_rejections(
        FlowSpec("indicadas", "x"),
        {"a": REASON_NO_OFFICIAL_DOCUMENT, "b": "documento de apoio", "c": "prazo encerrado em 2026-01-01"},
    )
    short = [c for c in calls if c[1] == 3]
    assert short == [({"a": REASON_NO_OFFICIAL_DOCUMENT}, 3)]
    others = {k for entries, ttl in calls if ttl != 3 for k in entries}
    assert others == {"b", "c"}


def test_the_new_reason_removes_the_old_card_and_the_others_keep_their_rules():
    sink = Sink()
    common.retire_refused(sink, {
        "https://a": REASON_NO_OFFICIAL_DOCUMENT,
        "https://b": SUPPORTING_DOCUMENT_REASON,
        "https://c": "prazo encerrado em 2026-01-01",
        "https://d": "fora do tema: concurso",
    })
    assert sink.remove == {"https://a", "https://b"} and sink.close == {"https://c"}
