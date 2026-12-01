"""Testes offline de composição editorial, contingência, enriquecimento e entrega multiparte (feature 001)."""

import json
from datetime import date
from pathlib import Path

import pytest
import requests

from src.flows import recommend_flow
from src.recommendation import edital_enricher, editorial, matcher, message
from src.recommendation.embeddings import IEmbeddingService
from src.recommendation.horizon_profiles import ORIGIN_HORIZON, Professor, ProjectRef, ResearchGroup
from src.recommendation.sent_store import FILENAME as SENT_FILENAME
from src.recommendation.telegram_client import TelegramError

TODAY = date(2026, 11, 30)
FIXTURES = Path(__file__).parent / "fixtures" / "recomendacao"


def _load_fixtures():
    return json.loads((FIXTURES / "editorial_fixtures.json").read_text(encoding="utf-8"))


def _sample_rec(edital=None):
    data = _load_fixtures()
    edital = edital or data["edital_completo"]
    p1 = Professor(
        nome="Gabriel Tozatto Zago",
        campus="Serra",
        titulacao="doutorado",
        curso_titulacao="Engenharia Elétrica",
        tem_lattes=True,
        projetos=[
            ProjectRef(
                titulo="Inteligência artificial explicável para diagnóstico cardiovascular",
                papel="coordena",
                ano_inicio=2025,
                ano_fim=2028,
            )
        ],
        temas=["Inteligência Artificial", "Saúde"],
    )
    p2 = Professor(
        nome="Sérgio Nery Simões",
        campus="Serra",
        titulacao="doutorado",
        curso_titulacao="Computação",
        tem_lattes=True,
        projetos=[
            ProjectRef(
                titulo="Inteligência Artificial Aplicada à Medicina de Precisão",
                papel="coordena",
                ano_inicio=2022,
                ano_fim=2024,
            )
        ],
        temas=["Inteligência Artificial"],
    )
    p3 = Professor(
        nome="Gustavo Maia de Almeida",
        campus="Serra",
        titulacao="doutorado",
        curso_titulacao="Computação",
        tem_lattes=True,
        projetos=[
            ProjectRef(
                titulo="Sistema Baseado em IA para Raio-X de Tórax (Priori-X)",
                papel="coordena",
                ano_inicio=2025,
                ano_fim=None,
            )
        ],
        temas=["Visão Computacional"],
    )
    leds = ResearchGroup(
        nome="Laboratório de Extensão em Desenvolvimento de Soluções",
        sigla="LEDS",
        campus="Serra",
        descricao="Ontologias, integração de dados e engenharia de plataformas",
        temas=["Ontologias", "Integração de Dados"],
        texto="LEDS ontologias integração de dados",
        hash="leds",
    )
    return matcher.Recomendacao(
        edital=edital,
        indicacoes=[
            matcher.Indicacao(p1, 0.9, "Doutorado", projetos_relevantes=p1.projetos, temas_em_comum=p1.temas),
            matcher.Indicacao(p2, 0.85, "Doutorado", projetos_relevantes=p2.projetos, temas_em_comum=p2.temas),
            matcher.Indicacao(p3, 0.8, "Doutorado", projetos_relevantes=p3.projetos, temas_em_comum=p3.temas),
        ],
        limite=0.5,
        grupos=[matcher.GroupIndicacao(leds, 0.82, "ontologias, integração de dados e engenharia de plataformas")],
    )


# ---- US1: Enriquecimento sob demanda, composição IA e renderização completa ----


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
        edital_sem_detalhes,
        session=http,
        pdf_extractor=lambda raw: "Valor global R$ 120 milhões. Dúvidas: contato@finep.gov.br",
    )
    assert http.urls == ["https://finep.gov.br/edital.pdf"]
    assert "R$ 120 milhões" in text


def test_on_demand_pdf_enrichment_skips_when_description_already_rich():
    edital_completo = _load_fixtures()["edital_completo"]
    assert not edital_enricher.needs_document_enrichment(edital_completo)
    assert edital_enricher.fetch_main_document_text(edital_completo) == ""


def test_llm_editorial_composer_and_full_html_rendering():
    rec = _sample_rec()
    llm_json = {
        "subject": "Oportunidade Finep: R$ 120 mi para pesquisa não clínica e clínica para o SUS (IA e dados com até R$ 10 mi por projeto)",
        "resumo_executivo": "A Finep, em parceria com o MCTI e o Ministério da Saúde, abriu a Seleção Pública com R$ 120 milhões não reembolsáveis, exclusivos para ICTs, para projetos de até 36 meses.",
        "linhas": [
            {"titulo": "Grupo 1 – Plataformas não clínicas", "detalhes": "R$ 40 mi; R$ 5 a 15 mi por proposta"},
            {"titulo": "Grupo 3 – IA e dados para estudos clínicos", "detalhes": "R$ 20 mi; R$ 5 a 10 mi por proposta"},
        ],
        "aderencia_campus": "Avaliamos que o Grupo 3 é uma oportunidade real para o Campus Serra.",
        "direcionamento_pratico": "A proposta precisará direcionar essas competências para o ciclo dos estudos clínicos e contar com parceiro externo.",
        "prazos": [
            {"data_hora": "15/01/2027, às 18h", "evento": "cadastro institucional na Plataforma Finep (SISGON)"},
            {"data_hora": "04/03/2027, às 18h", "evento": "submissão das propostas"},
        ],
        "fluxo_continuo": False,
        "email_duvidas": "cp_pesquisa_clinica_ict@finep.gov.br",
        "areas_relacionadas": ["saúde", "dados", "desenvolvimento de software"],
    }
    composer = editorial.LLMEditorialComposer(llm_call=lambda sys_p, usr_p: json.dumps(llm_json, ensure_ascii=False))
    brief = composer.compose(rec, "Serra", TODAY)
    assert brief.origem_sintese == editorial.ORIGIN_AI

    html_msg = message.render_editorial_message(rec, brief, TODAY, signature=editorial.SignatureConfig())
    assert "<b>Subject: Oportunidade Finep: R$ 120 mi" in html_msg
    assert "Prezados professores e professoras," in html_msg
    assert "A chamada tem as seguintes linhas:" in html_msg
    assert "Grupo 3 – IA e dados para estudos clínicos (R$ 20 mi; R$ 5 a 10 mi por proposta)" in html_msg
    assert "https://ifesserra-lab.github.io/horizon/" in html_msg
    assert '• Gabriel Tozatto Zago – coordena "Inteligência artificial explicável para diagnóstico cardiovascular" (2025–2028)' in html_msg
    assert '• Sérgio Nery Simões – coordenou "Inteligência Artificial Aplicada à Medicina de Precisão" (2022–2024)' in html_msg
    assert '• Gustavo Maia de Almeida – coordena "Sistema Baseado em IA para Raio-X de Tórax (Priori-X)" (desde 2025)' in html_msg
    assert "• LEDS – ontologias, integração de dados e engenharia de plataformas" in html_msg
    assert "A lista não é fechada. Outros colegas com experiência em saúde, dados ou desenvolvimento de software são bem-vindos." in html_msg
    assert "15/01/2027, às 18h – cadastro institucional na Plataforma Finep (SISGON)" in html_msg
    assert "[data]" in html_msg and "[data/local/link]" in html_msg
    assert "Página da chamada: https://www.finep.gov.br/l/1171625" in html_msg
    assert "Dúvidas (FINEP): cp_pesquisa_clinica_ict@finep.gov.br" in html_msg
    assert "Paulo Sérgio dos Santos Júnior" in html_msg


def test_horizon_europe_edital_also_uses_editorial_format():
    hz_edital = {
        "nome": "HORIZON-CL4-2026 AI in Healthcare",
        "descrição": "European consortium call for trustworthy AI in clinical workflows.",
        "orgão_fomento": "Horizon Europe",
        "fonte_key": "horizon",
        "status": "aberto",
        "data_encerramento": "2027-02-15",
        "link": "https://ec.europa.eu/horizon/ai-health",
        "cronograma": [],
        "tags": ["AI", "Healthcare"],
    }
    rec = _sample_rec(hz_edital)
    brief = editorial.DeterministicEditorialComposer().compose(rec, "Serra", TODAY)
    units = message.build_delivery_units([], [(rec, brief)], [], TODAY, "Serra")
    assert any(u.kind == "divider" and "Horizon Europe" in u.parts[0] for u in units)
    hz_unit = next(u for u in units if u.kind == "edital")
    assert "<b>Subject: Oportunidade Horizon Europe:" in hz_unit.parts[0]
    assert "Prezados professores e professoras," in hz_unit.parts[0]


# ---- US2: Rigor factual, dados parciais e contingência determinística ----


def test_partial_continuous_edital_and_professor_without_projects():
    edital_parcial = _load_fixtures()["edital_parcial_continuo"]
    prof_sem_proj = Professor(
        nome="Francisco de Assis Boldt",
        campus="Serra",
        titulacao="doutorado",
        curso_titulacao="Computação",
        tem_lattes=True,
        projetos=[],
        temas=["Inteligência Artificial", "Saúde Mental"],
    )
    rec = matcher.Recomendacao(
        edital=edital_parcial,
        indicacoes=[
            matcher.Indicacao(
                prof_sem_proj,
                0.8,
                "Doutorado em Computação",
                projetos_relevantes=[],
                temas_em_comum=["Inteligência Artificial", "Saúde Mental"],
            )
        ],
    )
    brief = editorial.DeterministicEditorialComposer().compose(rec, "Serra", TODAY)
    assert brief.fluxo_continuo is True
    assert brief.linhas == []
    assert brief.email_duvidas == ""

    empty_sig = editorial.SignatureConfig(nome="", setor="", email="", horizon_url="https://ifesserra-lab.github.io/horizon/")
    rendered = message.render_editorial_message(rec, brief, TODAY, signature=empty_sig)
    assert "A chamada tem as seguintes linhas:" not in rendered
    assert "Fluxo contínuo" in rendered
    assert "Dúvidas" not in rendered
    assert "Atenciosamente" not in rendered
    assert "• Francisco de Assis Boldt – atua em Inteligência Artificial, Saúde Mental" in rendered
    assert "coordena" not in rendered


def test_hallucinated_email_is_rejected_and_llm_failure_uses_fallback():
    rec = _sample_rec(_load_fixtures()["edital_parcial_continuo"])
    # Caso 1: LLM inventa e-mail inexistente na fonte -> deve ser descartado.
    bad_email_composer = editorial.LLMEditorialComposer(
        llm_call=lambda s, u: json.dumps(
            {
                "subject": "Oportunidade FAPES: IA",
                "resumo_executivo": "Resumo factual.",
                "email_duvidas": "inventado@fapes.es.gov.br",
            }
        )
    )
    brief = bad_email_composer.compose(rec, "Serra", TODAY)
    assert brief.origem_sintese == editorial.ORIGIN_AI
    assert brief.email_duvidas == ""

    # Caso 2: LLM falha -> cai automaticamente na contingência determinística (FR-018).
    def boom(s, u):
        raise RuntimeError("429 quota exceeded")

    fallback_composer = editorial.LLMEditorialComposer(llm_call=boom)
    brief_fb = fallback_composer.compose(rec, "Serra", TODAY)
    assert brief_fb.origem_sintese == editorial.ORIGIN_FALLBACK
    assert "FAPES" in brief_fb.subject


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


# ---- US3: Split multiparte limpo e marcação atômica por edital ----


def test_split_editorial_parts_preserves_paragraphs_urls_and_numbering():
    rec = _sample_rec()
    brief = editorial.DeterministicEditorialComposer().compose(rec, "Serra", TODAY)
    long_line = "Detalhes extensos sobre a linha temática de pesquisa clínica e desenvolvimento de software " * 12
    brief.linhas = [editorial.ThematicLine(f"Grupo {i}", long_line) for i in range(1, 6)]
    rendered = message.render_editorial_message(rec, brief, TODAY)
    assert len(rendered) > message.PART_LIMIT

    parts = message.split_editorial_parts(rendered, limit=message.PART_LIMIT)
    assert len(parts) > 1
    for i, part in enumerate(parts, 1):
        assert len(part) <= message.PART_LIMIT
        assert part.endswith(f"(Parte {i}/{len(parts)})")
    joined = "\n".join(parts)
    assert "https://www.finep.gov.br/l/1171625" in joined
    assert "https://ifesserra-lab.github.io/horizon/" in joined


def test_atomic_per_edital_marking_on_telegram_failure(tmp_path, monkeypatch):
    monkeypatch.setenv("RECOMENDACAO_DESVIOS", "0.5")
    output = tmp_path / "output"
    registry = tmp_path / "registry"
    output.mkdir()
    data = _load_fixtures()
    e1 = dict(data["edital_completo"], link="https://finep.gov.br/e1", nome="Edital 1 IA Saúde")
    e2 = dict(data["edital_completo"], link="https://finep.gov.br/e2", nome="Edital 2 IA Saúde")
    e3 = dict(
        data["edital_parcial_continuo"],
        link="https://fapes.es.gov.br/e3",
        nome="Edital 3 Química Orgânica",
        descrição="Pesquisa em química orgânica e catálise.",
        tags=["Química"],
        elegibilidade={"titulacao_minima": "", "areas_conhecimento": ["Química"], "requisitos_resumo": ""},
    )
    (output / "e1.json").write_text(json.dumps(e1, ensure_ascii=False), encoding="utf-8")
    (output / "e2.json").write_text(json.dumps(e2, ensure_ascii=False), encoding="utf-8")
    (output / "e3.json").write_text(json.dumps(e3, ensure_ascii=False), encoding="utf-8")

    p1 = Professor(
        nome="Gabriel Tozatto Zago",
        campus="Serra",
        titulacao="doutorado",
        curso_titulacao="Computação",
        tem_lattes=True,
        itens=["Inteligência Artificial", "Saúde"],
        texto="Inteligência Artificial Saúde",
        hash="p1",
        temas=["Inteligência Artificial", "Saúde"],
        projetos=[ProjectRef(titulo="IA na Saúde", papel="coordena", ano_inicio=2025, ano_fim=2028)],
    )
    p2 = Professor(
        nome="Outro Químico",
        campus="Serra",
        titulacao="doutorado",
        curso_titulacao="Química",
        tem_lattes=True,
        itens=["Química"],
        texto="Química orgânica",
        hash="p2",
        temas=["Química"],
    )

    class FixedEmbedder(IEmbeddingService):
        def embed(self, texts):
            return [[0.0, 1.0] if "Química" in t else [1.0, 0.0] for t in texts]

    class FailOnThirdSend:
        can_send = True

        def __init__(self):
            self.sent = []

        def send(self, text):
            # 1=header, 2=edital 1 (sucesso), 3=edital 2 (falha!)
            if len(self.sent) >= 2:
                raise TelegramError("HTTP 500 Internal Error")
            self.sent.append(text)

    tg = FailOnThirdSend()
    code = recommend_flow.run(
        today=TODAY,
        profiles_loader=lambda: ([p1, p2], [], ORIGIN_HORIZON),
        embedder=FixedEmbedder(),
        telegram=tg,
        output_dir=str(output),
        registry_dir=str(registry),
        composer=editorial.DeterministicEditorialComposer(),
        document_fetcher=lambda edital: "",
    )
    assert code == 1
    sent_data = json.loads((registry / SENT_FILENAME).read_text(encoding="utf-8"))
    assert "https://finep.gov.br/e1" in sent_data
    assert "https://finep.gov.br/e2" not in sent_data
