"""Explicação do edital, porquê verificado, valor verificado e contingência (spec 020), e enriquecimento (feature 001)."""

import json
from datetime import date
from pathlib import Path

import pytest
import requests

from src.recommendation import edital_enricher, editorial, matcher
from src.recommendation.horizon_profiles import Professor, ProjectRef

TODAY = date(2026, 11, 30)
FIXTURES = Path(__file__).parent / "fixtures" / "recomendacao"
DOCUMENT = (
    "Seleção Pública MCTI/Finep/FNDCT/MS. Valor global de R$ 120.000.000,00 (cento e vinte milhões). "
    "Dúvidas: cp_pesquisa_clinica_ict@finep.gov.br"
)


def _fixtures():
    return json.loads((FIXTURES / "editorial_fixtures.json").read_text(encoding="utf-8"))


def _person(nome, projetos=(), artigos=(), temas=()):
    professor = Professor(nome=nome, campus="Serra", titulacao="doutorado", curso_titulacao="Computação",
                          tem_lattes=True, temas=list(temas))
    return matcher.Indicacao(professor, 0.9, projetos_relevantes=list(projetos), temas_em_comum=list(temas),
                             artigos_relevantes=list(artigos))


ECG = ProjectRef(titulo="Inteligência artificial explicável para diagnóstico cardiovascular",
                 papel="coordena", ano_inicio=2025, ano_fim=2028)


def _rec(edital=None):
    return matcher.Recomendacao(
        edital=edital or _fixtures()["edital_completo"],
        indicacoes=[
            _person("Gabriel Tozatto Zago", projetos=[ECG], temas=["Inteligência Artificial"]),
            _person("Sérgio Nery Simões", artigos=["Deep learning para laudos de raio-X de tórax"]),
            _person("Gustavo Maia de Almeida", temas=["Ciência de Dados"]),
        ],
    )


def _composer(answer):
    return editorial.LLMEditorialComposer(api_key="teste", llm_call=lambda s, u: json.dumps(answer, ensure_ascii=False))


# ---- validação do porquê ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "frase, aceita",
    [
        ('Coordena o projeto "Inteligência artificial explicável para diagnóstico cardiovascular".', True),
        ("Trabalha com inteligencia artificial explicavel para diagnostico de doenças do coração.", True),  # 5 palavras seguidas
        ("Atua em Inteligência Artificial, tema central da chamada.", True),  # tema inteiro
        ("Tem ampla experiência na área e pode contribuir muito.", False),
        ("Trabalha com inteligência explicável.", False),  # trecho curto demais
        ('Coordena "Inteligência artificial explicável para diagnóstico cardiovascular". É ótimo. Tem bolsas.', False),
        ("Atua em Inteligência Artificial. " + "x" * 320, False),
    ],
)
def test_accept_reason(frase, aceita):
    ind = _person("Gabriel", projetos=[ECG], temas=["Inteligência Artificial"])
    assert editorial.accept_reason(frase, ind) is aceita


def test_reason_of_another_person_is_not_accepted():
    ind = _person("Sérgio", artigos=["Deep learning para laudos de raio-X de tórax"])
    assert not editorial.accept_reason('Coordena "Inteligência artificial explicável para diagnóstico cardiovascular".', ind)
    assert editorial.accept_reason('Publicou "Deep learning para laudos de raio-X de tórax".', ind)


# ---- composição pela IA -----------------------------------------------------------------------


def test_llm_brief_keeps_only_reasons_with_evidence_and_verified_value():
    rec = _rec()
    brief = _composer({
        "explicacao": "A Finep financia pesquisa clínica e não clínica para o SUS. Serve para ICTs com doutores.",
        "valor": "R$ 120.000.000,00",
        "email_duvidas": "cp_pesquisa_clinica_ict@finep.gov.br",
        "porques": [
            {"id": 1, "frase": 'Coordena "Inteligência artificial explicável para diagnóstico cardiovascular", ligado à linha de IA.'},
            {"id": 2, "frase": "É referência nacional em saúde digital."},
            {"id": 3, "frase": "Atua em Ciência de Dados, uma das áreas da chamada."},
            {"id": 9, "frase": "Atua em Ciência de Dados."},
        ],
    }).compose(rec, "Serra", TODAY, document_text=DOCUMENT)
    assert brief.origem_sintese == editorial.ORIGIN_AI
    assert brief.explicacao.startswith("A Finep financia")
    assert brief.valor == "R$ 120.000.000,00"
    assert brief.email_duvidas == "cp_pesquisa_clinica_ict@finep.gov.br"
    assert sorted(brief.porques) == [0, 2]
    assert brief.assunto == "Oportunidade: Seleção Pública MCTI/Finep/FNDCT/MS – Pesquisa Não Clínica e Clínica Estratégica para o SUS"


def test_invented_value_and_email_are_dropped():
    brief = _composer({
        "explicacao": "Financia pesquisa. Serve para ICTs.",
        "valor": "R$ 300 milhões",
        "email_duvidas": "inventado@finep.gov.br",
        "porques": [],
    }).compose(_rec(_fixtures()["edital_parcial_continuo"]), "Serra", TODAY, document_text="Texto sem valor nem contato.")
    assert brief.valor == ""
    assert brief.email_duvidas == ""


def test_too_long_explanation_uses_the_fallback():
    rec = _rec()
    brief = _composer({"explicacao": "Uma. Duas. Três. Quatro.", "porques": []}).compose(rec, "Serra", TODAY)
    assert brief.explicacao == editorial.DeterministicEditorialComposer().compose(rec, "Serra", TODAY).explicacao


def test_prompt_sends_only_the_evidence_of_each_person():
    seen = {}

    def capture(system_prompt, prompt):
        seen["payload"] = json.loads(prompt.split("Dados de entrada:\n", 1)[1])
        return "{}"

    editorial.LLMEditorialComposer(api_key="teste", llm_call=capture).compose(_rec(), "Serra", TODAY)
    pessoas = seen["payload"]["pessoas"]
    assert pessoas[0] == {
        "id": 1, "nome": "Gabriel Tozatto Zago",
        "evidencias": ['projeto "Inteligência artificial explicável para diagnóstico cardiovascular" (coordena, 2025–2028)',
                       'área "Inteligência Artificial"'],
    }
    assert pessoas[1]["evidencias"] == ['artigo "Deep learning para laudos de raio-X de tórax"']
    assert "grupos" not in json.dumps(seen["payload"], ensure_ascii=False)


@pytest.mark.parametrize("raw", ["429 quota exceeded", "not json"])
def test_ai_failure_uses_the_fallback(raw):
    def call(s, u):
        if raw.startswith("429"):
            raise RuntimeError(raw)
        return raw

    brief = editorial.LLMEditorialComposer(api_key="teste", llm_call=call).compose(_rec(), "Serra", TODAY)
    assert brief.origem_sintese == editorial.ORIGIN_FALLBACK
    assert brief.porques == {} and brief.valor == ""


def test_overloaded_ai_is_retried_with_a_ceiling():
    class ServerError(Exception):
        pass

    calls, waits = [], []

    def flaky(s, u):
        calls.append(1)
        if len(calls) < 3:
            raise ServerError("503 UNAVAILABLE")
        return json.dumps({"explicacao": "Financia IA. Serve para ICTs.", "porques": []})

    brief = editorial.LLMEditorialComposer(api_key="teste", llm_call=flaky, sleep=waits.append).compose(_rec(), "Serra", TODAY)
    assert brief.origem_sintese == editorial.ORIGIN_AI and len(calls) == 3 and waits == [5.0, 10.0]

    calls.clear()
    always = lambda s, u: (calls.append(1), (_ for _ in ()).throw(ServerError("503")))  # noqa: E731
    brief = editorial.LLMEditorialComposer(api_key="teste", llm_call=always, sleep=lambda s: None).compose(_rec(), "Serra", TODAY)
    assert brief.origem_sintese == editorial.ORIGIN_FALLBACK and len(calls) == 3


# ---- contingência ---------------------------------------------------------------------------


def test_fallback_explanation_comes_from_the_description():
    edital = dict(_fixtures()["edital_parcial_continuo"],
                  descrição="Apoio a projetos de IA. Serve para ICTs do ES. Tem três linhas. E mais uma.")
    brief = editorial.DeterministicEditorialComposer().compose(_rec(edital), "Serra", TODAY)
    assert brief.explicacao == "Apoio a projetos de IA. Serve para ICTs do ES."
    assert brief.assunto == "Oportunidade FAPES: Chamada de Fluxo Contínuo em Inteligência Artificial"
    assert brief.origem_sintese == editorial.ORIGIN_FALLBACK


def test_horizon_subject_has_the_consortium_prefix():
    edital = {"nome": "HORIZON-CL4-2026 AI in Healthcare", "orgão_fomento": "Horizon Europe",
              "fonte_key": "horizon", "descrição": "European call."}
    brief = editorial.DeterministicEditorialComposer().compose(_rec(edital), "Serra", TODAY)
    assert brief.assunto.startswith("[Horizon Europe – exige consórcio europeu] Oportunidade Horizon Europe:")


@pytest.mark.parametrize(
    "fonte, candidato, esperado",
    [
        ("Valor global de R$ 2.500.000,00.", "R$ 2.500.000,00", "R$ 2.500.000,00"),
        ("Valor global de R$ 2.500.000,00.", "R$ 3.000.000,00", ""),
        ("Até R$ 2,5 milhões por proposta.", "até R$ 2,5 milhões por proposta", "até R$ 2,5 milhões por proposta"),
        ("Sem valor.", "a definir", ""),
    ],
)
def test_extract_verified_value(fonte, candidato, esperado):
    assert editorial.extract_verified_value(fonte, candidato) == esperado


# ---- enriquecimento sob demanda (feature 001, sem mudança) --------------------------------


def test_on_demand_pdf_enrichment_fetches_when_details_missing():
    edital_sem_detalhes = {
        "nome": "Chamada Pública de Inovação",
        "descrição": "Apoio a projetos de pesquisa em saúde.",
        "fonte_key": "finep",
        "anexos": [
            {"titulo": "FAQ", "link": "https://finep.gov.br/faq.pdf", "tipo": "pdf"},
            {"titulo": "Edital de Seleção Pública", "link": "https://finep.gov.br/edital.pdf", "tipo": "pdf"},
        ],
    }
    assert edital_enricher.needs_document_enrichment(edital_sem_detalhes)

    class FakeResp:
        content = b"%PDF-fake"

        def raise_for_status(self):
            return None

    class FakeHTTP:
        def __init__(self):
            self.urls = []

        def get(self, url, timeout):
            self.urls.append(url)
            return FakeResp()

    http = FakeHTTP()
    text = edital_enricher.fetch_main_document_text(
        edital_sem_detalhes, session=http,
        pdf_extractor=lambda raw: "Valor global R$ 120 milhões. Dúvidas: contato@finep.gov.br",
    )
    assert http.urls == ["https://finep.gov.br/edital.pdf"]
    assert "R$ 120 milhões" in text


def test_on_demand_pdf_enrichment_skips_when_description_already_rich():
    edital_completo = _fixtures()["edital_completo"]
    assert not edital_enricher.needs_document_enrichment(edital_completo)
    assert edital_enricher.fetch_main_document_text(edital_completo) == ""


def test_pdf_enrichment_failure_returns_empty_without_raising():
    edital = {
        "nome": "Edital sem valores",
        "descrição": "Texto curto",
        "anexos": [{"titulo": "Edital 01/2026", "link": "https://exemplo/edital.pdf", "tipo": "pdf"}],
    }

    class BrokenHTTP:
        def get(self, url, timeout):
            raise requests.ConnectionError("timeout")

    assert edital_enricher.fetch_main_document_text(edital, session=BrokenHTTP()) == ""
