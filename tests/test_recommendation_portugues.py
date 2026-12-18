"""
Recomendação toda em português, menos o título, e o link do portal no fim (ajuste de 18/12/2026).

Casos reais: os 5 editais do Horizon Europe da primeira execução real (18/12/2026), salvos em
tests/fixtures/recomendacao/horizon_18_12_2026.json, e as 69 áreas do Horizon presentes no acervo.
"""

import json
from datetime import date
from pathlib import Path

import pytest

from src.recommendation import editorial, horizon_terms, matcher, message
from src.recommendation.horizon_profiles import Professor, ProjectRef

FIXTURES = Path(__file__).parent / "fixtures" / "recomendacao"
EDITAIS = json.loads((FIXTURES / "horizon_18_12_2026.json").read_text(encoding="utf-8"))
AREAS = [line for line in (FIXTURES / "horizon_areas_18_12_2026.txt").read_text(encoding="utf-8").splitlines() if line]
TODAY = date(2026, 12, 18)
PORTAL = "https://ifesserra-lab.github.io/portal_edital/"


def _edital(fragment):
    return next(e for e in EDITAIS if fragment in e["link"])


def _rec(edital):
    pessoa = Professor(nome="Ana Paula Klauck", campus="Serra", titulacao="doutorado", curso_titulacao="Letras",
                       tem_lattes=True, temas=["Patrimônio Cultural"])
    ind = matcher.Indicacao(pessoa, 0.9, projetos_relevantes=[
        ProjectRef(titulo="PROGRAMA REGULAR DE PROMOÇÃO DA CULTURA E DA ARTE NO IFES CAMPUS SERRA", papel="coordena",
                   ano_inicio=2025, ano_fim=2027)], temas_em_comum=["Patrimônio Cultural"])
    return matcher.Recomendacao(edital=edital, indicacoes=[ind])


# ---- tabela de áreas ------------------------------------------------------------------------------------


def test_every_horizon_area_in_the_collection_has_a_portuguese_name():
    missing = [area for area in AREAS if area != horizon_terms.PROGRAMME_NAME and area not in horizon_terms.AREAS_PT]
    assert missing == []


def test_no_translation_is_still_in_english():
    for english, portuguese in horizon_terms.AREAS_PT.items():
        assert horizon_terms.english_terms(portuguese) == [], (english, portuguese)


def test_unknown_areas_are_left_out_instead_of_shown_in_english():
    descricao = "Chamada: X. Área: Horizon Europe (HORIZON); Brand New Area; Cultural Heritage. Identificador da chamada no Funding & Tenders Portal: Y."
    assert horizon_terms.translate_areas(descricao) == ["Patrimônio Cultural"]


# ---- contingência (sem IA) -------------------------------------------------------------------------------------


@pytest.mark.parametrize("fragment", ["DIGITAL-EMERGING-05", "D3-25", "HERITAGE-08", "INFRA-02", "TOOL-08"])
def test_the_fallback_of_each_real_horizon_edital_is_in_portuguese(fragment):
    brief = editorial.DeterministicEditorialComposer().compose(_rec(_edital(fragment)), "Serra", TODAY)
    assert brief.explicacao.startswith("Chamada do programa Horizon Europe")
    assert horizon_terms.english_terms(brief.explicacao) == []
    for raw in ("Chamada: ", "Área: ", "DIGITAL", "ENERGY", "Global Challenges", "Identificador da chamada"):
        assert raw not in brief.explicacao


def test_the_robotics_call_names_its_areas_in_portuguese():
    brief = editorial.DeterministicEditorialComposer().compose(_rec(_edital("DIGITAL-EMERGING-05")), "Serra", TODAY)
    assert "Inteligência Artificial e Robótica" in brief.explicacao and "Digital, Indústria e Espaço" in brief.explicacao


def test_the_title_stays_original():
    edital = _edital("HERITAGE-08")
    brief = editorial.DeterministicEditorialComposer().compose(_rec(edital), "Serra", TODAY)
    assert edital["nome"] in brief.assunto


# ---- caminho da IA ---------------------------------------------------------------------------------------------


def _composer(answer):
    return editorial.LLMEditorialComposer(api_key="teste", llm_call=lambda s, u: json.dumps(answer, ensure_ascii=False))


def test_an_explanation_with_english_areas_is_refused_and_the_portuguese_fallback_is_used():
    edital = _edital("HERITAGE-08")
    answer = {"explicacao": "O edital financia propostas na área de Culture, creativity and inclusive society e Cultural Heritage.",
              "porques": []}
    brief = _composer(answer).compose(_rec(edital), "Serra", TODAY)
    assert horizon_terms.english_terms(brief.explicacao) == []
    assert "Patrimônio Cultural" in brief.explicacao


def test_a_reason_with_english_areas_is_refused_and_a_portuguese_one_is_accepted():
    edital = _edital("HERITAGE-08")
    english = {"explicacao": "O edital apoia pesquisas sobre patrimônio cultural imaterial.",
               "porques": [{"id": 1, "frase": 'Coordena o projeto "PROGRAMA REGULAR DE PROMOÇÃO DA CULTURA E DA ARTE NO IFES '
                                             'CAMPUS SERRA", dialogando com o tema de Cultural Heritage do edital.'}]}
    assert _composer(english).compose(_rec(edital), "Serra", TODAY).porques == {}
    portuguese = {"explicacao": "O edital apoia pesquisas sobre patrimônio cultural imaterial.",
                  "porques": [{"id": 1, "frase": 'Coordena o projeto "PROGRAMA REGULAR DE PROMOÇÃO DA CULTURA E DA ARTE NO IFES '
                                                'CAMPUS SERRA", ligado ao tema de patrimônio cultural do edital.'}]}
    brief = _composer(portuguese).compose(_rec(edital), "Serra", TODAY)
    assert brief.explicacao.startswith("O edital apoia") and 0 in brief.porques


def test_the_prompt_asks_for_portuguese_and_carries_the_translated_areas():
    edital = _edital("DIGITAL-EMERGING-05")
    seen = {}

    def call(system, user):
        seen["system"], seen["user"] = system, user
        return json.dumps({"explicacao": "Apoia robótica com inteligência artificial na indústria.", "porques": []})

    editorial.LLMEditorialComposer(api_key="teste", llm_call=call).compose(_rec(edital), "Serra", TODAY)
    assert "português do Brasil" in seen["system"] and "traduza as áreas" in seen["system"]
    assert "Inteligência Artificial e Robótica" in seen["user"] and "areas_em_portugues" in seen["user"]


def test_a_brazilian_edital_keeps_its_own_description_in_the_fallback():
    edital = {"nome": "EDITAL FAPES Nº 28/2026 – ELAS INOVAM", "descrição": "Apoia projetos de inovação liderados por mulheres.",
              "fonte_key": "fapes", "link": "https://fapes.es.gov.br/e.pdf"}
    brief = editorial.DeterministicEditorialComposer().compose(_rec(edital), "Serra", TODAY)
    assert brief.explicacao == "Apoia projetos de inovação liderados por mulheres."


# ---- link do portal --------------------------------------------------------------------------------------------


def test_every_message_ends_with_the_portal_link(monkeypatch):
    monkeypatch.delenv(editorial.PORTAL_URL_ENV, raising=False)
    rec = _rec(_edital("HERITAGE-08"))
    brief = editorial.DeterministicEditorialComposer().compose(rec, "Serra", TODAY)
    text = message.render_editorial_message(rec, brief, TODAY)
    links = text.split("Página da chamada:")[1]
    assert f"Portal de Editais: {PORTAL}" in links
    assert text.index("Portal de Editais") < text.index("Atenciosamente")


def test_the_portal_link_is_configurable(monkeypatch):
    monkeypatch.setenv(editorial.PORTAL_URL_ENV, "https://exemplo.org/editais/")
    rec = _rec(_edital("HERITAGE-08"))
    brief = editorial.DeterministicEditorialComposer().compose(rec, "Serra", TODAY)
    assert "Portal de Editais: https://exemplo.org/editais/" in message.render_editorial_message(rec, brief, TODAY)


def test_the_reminder_also_ends_with_the_portal_link(monkeypatch):
    monkeypatch.delenv(editorial.PORTAL_URL_ENV, raising=False)
    text = message.reminder_text([{"nome": "EDITAL Nº 2/2026", "data_encerramento": "2026-12-19", "link": "https://x"}], 7)
    assert text.splitlines()[-1] == f"Portal de Editais: {PORTAL}"
