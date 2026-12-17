"""Como o que a comunidade traz entra num edital publicado (spec 017)."""

from datetime import date

from src.components.transforms.complement_rules import (
    amended_fields,
    completable_fields,
    merge_complement,
    retire,
)

TODAY = date(2026, 12, 16)
PUBLICADO = {
    "nome": "Edital 3/2026", "status": "aberto", "data_abertura": "2026-12-01", "data_encerramento": "2027-03-10",
    "cronograma": [{"evento": "Abertura", "data": "2026-12-01"}, {"evento": "Encerramento das inscrições", "data": "2027-03-10"}],
    "anexos": [{"titulo": "Edital", "link": "https://u.br/e3.pdf", "tipo": "pdf"}],
    "publico_alvo": [], "valor_estimado": None, "chamadas": [], "proxima_etapa": None,
}


def test_completable_only_empty_fields():
    comunidade = {"publico_alvo": ["pesquisadores"], "data_encerramento": "2027-04-30", "anexos": [{"link": "x"}]}
    assert completable_fields(PUBLICADO, comunidade) == {"publico_alvo": ["pesquisadores"]}


def test_merge_completes_without_replacing():
    merged, changed = merge_complement(PUBLICADO, {"completados": {"publico_alvo": ["a"], "data_encerramento": "2030-01-01"}}, TODAY)
    assert changed == ["publico_alvo"] and merged["data_encerramento"] == "2027-03-10"


def test_amendment_changes_deadline_and_keeps_other_steps():
    alteracao = {"data_encerramento": "2027-03-20", "cronograma": [{"evento": "Encerramento das inscrições", "data": "2027-03-20"}], "valor_estimado": None}
    complemento = {"anexos": [{"titulo": "Retificação 1", "link": "https://u.br/ret1.pdf", "tipo": "pdf"}], "alterados": amended_fields(alteracao)}
    merged, changed = merge_complement(PUBLICADO, complemento, TODAY)
    assert set(changed) == {"anexos", "data_encerramento", "cronograma"}
    assert merged["data_encerramento"] == "2027-03-20" and merged["status"] == "aberto"
    assert {"evento": "Abertura", "data": "2026-12-01"} in merged["cronograma"]
    assert {"evento": "Encerramento das inscrições", "data": "2027-03-20"} in merged["cronograma"]
    assert len(merged["anexos"]) == 2 and merged["proxima_etapa"]["data"] == "2027-03-20"


def test_amendment_to_a_past_date_closes():
    merged, _ = merge_complement(PUBLICADO, {"alterados": {"data_encerramento": "2026-12-10"}}, TODAY)
    assert merged["status"] == "encerrado"


def test_same_attachment_only_once():
    anexo = {"titulo": "Edital", "link": "https://u.br/e3.pdf", "tipo": "pdf"}
    merged, changed = merge_complement(PUBLICADO, {"anexos": [anexo]}, TODAY)
    assert changed == [] and len(merged["anexos"]) == 1


def test_retire_what_the_source_brings():
    complemento = {
        "anexos": [{"titulo": "Retificação 1", "link": "https://f/ret1.pdf"}],
        "alterados": {"data_encerramento": "2027-03-20"},
        "completados": {"publico_alvo": ["a"]},
    }
    pela_fonte = {"anexos": [{"link": "https://f/ret1.pdf"}], "publico_alvo": ["b"]}
    entry, removed = retire(complemento, pela_fonte)
    assert entry == {"anexos": [], "alterados": {}, "completados": {}}
    assert len(removed) == 3


def test_retire_keeps_what_the_source_lacks():
    complemento = {"anexos": [{"link": "https://f/ret1.pdf"}], "alterados": {"data_encerramento": "2027-03-20"}, "completados": {}}
    entry, removed = retire(complemento, {"anexos": []})
    assert entry["anexos"] and entry["alterados"] and removed == []


# ---- Spec 023: a modalidade só vem de quem leu o edital ----------------------------------------


def test_modality_is_never_completed_from_the_community():
    comunidade = {"modalidade": "fluxo-contínuo", "publico_alvo": ["pesquisadores"], "anexos": []}
    assert completable_fields(PUBLICADO, comunidade) == {"publico_alvo": ["pesquisadores"]}


def test_merge_ignores_modality_and_completes_the_rest():
    complemento = {"completados": {"modalidade": "fluxo-contínuo", "publico_alvo": ["pesquisadores"]}}
    merged, changed = merge_complement({**PUBLICADO, "modalidade": ""}, complemento, TODAY)
    assert changed == ["publico_alvo"] and merged["modalidade"] == ""


def test_an_old_stored_complement_with_modality_is_ignored_when_reapplied(tmp_path):
    import json

    from src import community_complements_store as store
    from src.components.transforms.collection_guard import reapply_complements

    output = tmp_path / "output"
    output.mkdir()
    edital = {**PUBLICADO, "link": "https://u.br/e3.pdf", "fonte_key": "capes", "modalidade": "", "nome": "Edital 3/2026",
              "orgão_fomento": "CAPES"}
    (output / "e3.json").write_text(json.dumps(edital), encoding="utf-8")
    store_path = str(tmp_path / "complementos.json")
    data = store.load(store_path)
    store.upsert_complement(data, "https://u.br/e3.pdf", "capes", TODAY, "https://outra.br/e3",
                            completados={"modalidade": "fluxo-contínuo", "publico_alvo": ["pesquisadores"]})
    store.save(data, store_path)
    updates = reapply_complements(["https://u.br/e3.pdf"], str(output), str(tmp_path / "arq"), store_path, TODAY)
    assert len(updates) == 1
    merged = updates[0][1]
    assert merged["modalidade"] == "" and merged["publico_alvo"] == ["pesquisadores"]


def test_the_modality_the_source_declared_is_kept():
    publicado = {**PUBLICADO, "modalidade": "fluxo-contínuo"}
    merged, changed = merge_complement(publicado, {"completados": {"modalidade": "outra"}}, TODAY)
    assert merged["modalidade"] == "fluxo-contínuo" and changed == []
