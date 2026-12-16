"""Leitura do formulário "Indicar fonte de editais" (spec 018)."""

from pathlib import Path

from src.components.sources.source_suggestion import is_fonte, parse_fonte

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "fontes_formulario"


def body(name):
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_full_form():
    assert parse_fonte(body("issue_fonte_ufmg.md")) == {
        "pagina_editais": "https://www.ufmg.br/prpq/editais/",
        "instituicao": "UFMG – Pró-Reitoria de Pesquisa",
        "exemplo_edital": "https://www.ufmg.br/prpq/editais/edital-pibic-2026-2027.pdf",
        "tipo_oferta": ["Pesquisa e bolsas", "Extensão e divulgação científica"],
    }


def test_form_without_optional_fields():
    fields = parse_fonte(body("issue_fonte_sem_exemplo.md"))
    assert fields["exemplo_edital"] == "" and fields["tipo_oferta"] == []
    assert "observacoes" not in fields


def test_observations_never_come_out():
    assert "duas abas" not in str(parse_fonte(body("issue_fonte_ufmg.md")))


def test_is_fonte_by_title_or_label():
    assert is_fonte({"title": "[Fonte] UFMG", "labels": []})
    assert is_fonte({"title": "Página da UFMG", "labels": [{"name": "indicacao-fonte"}]})
    assert not is_fonte({"title": "[Indicação] Edital 3/2026", "labels": [{"name": "indicacao-edital"}]})
