"""Regras da leitura visual (spec 013)."""

import pytest

from src.components.transforms import visual_reading as vr


@pytest.mark.parametrize(
    "text, pages, esperado",
    [
        ("", None, vr.REASON_NO_TEXT),
        ("   \n ", 3, vr.REASON_NO_TEXT),
        (None, None, vr.REASON_NO_TEXT),
        ("x" * 150, None, vr.REASON_LITTLE_TEXT),
        ("x" * 500, 3, vr.REASON_LITTLE_TEXT),   # 166 por página
        ("x" * 700, 3, ""),                       # 233 por página
        ("x" * 250, None, ""),
    ],
)
def test_reason_for_visual(text, pages, esperado):
    assert vr.reason_for_visual(text, pages) == esperado


def test_limits():
    assert vr.within_limits(b"x", 60) == (True, "")
    assert vr.within_limits(b"x", 61) == (False, vr.LIMIT_PAGES)
    assert vr.within_limits(b"x" * (20 * 1024 * 1024 + 1), 1) == (False, vr.LIMIT_SIZE)
    assert vr.within_limits(None, None) == (True, "")


def test_env_values(monkeypatch):
    monkeypatch.setenv(vr.MIN_CHARS_PER_PAGE_ENV, "50")
    assert vr.reason_for_visual("x" * 60) == ""
    monkeypatch.setenv(vr.MAX_PER_RUN_ENV, "zero")
    assert vr.max_per_run() == 10
    monkeypatch.setenv(vr.MAX_PAGES_ENV, "-3")
    assert vr.max_pages() == 60


def test_pdf_pages_of_invalid_bytes():
    assert vr.pdf_pages(b"nao e pdf") is None
    assert vr.pdf_pages(None) is None
