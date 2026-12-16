"""Sink: mesmo documento com outro `?v=` cai no mesmo arquivo; remove_files (spec 019)."""

import json

from src.components.sinks.json_sink import LocalJSONSink
from src.domain.models import EditalDomain


def domain(link):
    return EditalDomain(nome="EDITAL FAPES Nº 28/2026 – ELAS INOVAM", descrição="d", orgão_fomento="FAPES",
                        categoria="inovação", status="aberto", data_abertura="", data_encerramento="2026-12-22",
                        link=link, cronograma=[], tags=[])


def test_new_cache_param_overwrites_the_same_file(tmp_path):
    sink = LocalJSONSink(str(tmp_path))
    sink.write([domain("https://fapes.es.gov.br/e.pdf?v=1794337738000")])
    sink.write([domain("https://fapes.es.gov.br/e.pdf?v=1794337738426")])
    files = list(tmp_path.glob("*.json"))
    assert len(files) == 1 and json.loads(files[0].read_text(encoding="utf-8"))["link"].endswith("426")


def test_remove_files(tmp_path):
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    a.write_text("{}"), b.write_text("{}")
    assert LocalJSONSink(str(tmp_path)).remove_files([str(a), str(tmp_path / "nao_existe.json")]) == 1
    assert not a.exists() and b.exists()
