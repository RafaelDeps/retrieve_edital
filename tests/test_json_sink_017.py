"""O sink não grava campos internos e atualiza JSON publicado (spec 017)."""

import json

from src.components.sinks.json_sink import LocalJSONSink, record_of
from src.domain.models import EditalDomain


def domain(**extra):
    base = dict(
        nome="Edital 3/2026", descrição="d", orgão_fomento="UFES", categoria="pesquisa", status="aberto",
        data_abertura="", data_encerramento="2027-03-10", link="https://u.br/e3.pdf", cronograma=[], tags=[],
    )
    base.update(extra)
    return EditalDomain(**base)


def test_internal_fields_are_not_written(tmp_path):
    sink = LocalJSONSink(output_dir=str(tmp_path / "output"))
    sink.write([domain(amends={"numero": 3, "ano": 2026})])
    (path,) = list((tmp_path / "output").glob("*.json"))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "amends" not in data and data["nome"] == "Edital 3/2026"
    assert "amends" not in record_of(domain())


def test_update_existing(tmp_path):
    path = tmp_path / "e.json"
    path.write_text("{}", encoding="utf-8")
    assert LocalJSONSink(output_dir=str(tmp_path)).update_existing(str(path), {"nome": "Edital", "anexos": [1]})
    assert json.loads(path.read_text(encoding="utf-8")) == {"nome": "Edital", "anexos": [1]}
