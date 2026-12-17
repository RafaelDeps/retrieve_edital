"""Regras da escolha de pessoas (spec 012, revista na spec 020: sem grupos, evidências tipadas)."""

from datetime import date

import pytest

from src.recommendation import matcher
from src.recommendation.horizon_profiles import Professor, ProjectRef

TODAY = date(2026, 11, 30)


def prof(nome="Ana", titulacao="doutorado", curso="Sociologia", itens=(), lattes=True):
    """Os itens viram as áreas da pessoa (a evidência mais simples)."""
    return Professor(nome, "Serra", titulacao, curso, lattes, list(itens), f"texto {nome}", nome, temas=list(itens))


def test_relative_threshold(monkeypatch):
    monkeypatch.delenv("RECOMENDACAO_DESVIOS", raising=False)
    assert matcher.threshold([0.0, 0.0, 0.0]) == 0.0
    assert matcher.threshold([-0.1, 0.0, 0.1]) == pytest.approx(1.5 * 0.0816, abs=1e-3)  # padrão: médio
    monkeypatch.setenv("RECOMENDACAO_DESVIOS", "1")
    assert matcher.threshold([-0.1, 0.0, 0.1]) == pytest.approx(0.0816, abs=1e-3)
    monkeypatch.setenv("RECOMENDACAO_DESVIOS", "2")
    assert matcher.threshold([-0.1, 0.0, 0.1]) == pytest.approx(0.1633, abs=1e-3)


def test_generic_profile_does_not_win_everything(monkeypatch):
    """Prévia real (27/11/2026): um perfil "parecido com tudo" aparecia em todos os editais."""
    monkeypatch.setenv("RECOMENDACAO_LIMITE_MINIMO", "0.1")
    monkeypatch.setenv("RECOMENDACAO_DESVIOS", "1")
    gen = prof("Genérico", itens=["Saúde e energia"])
    saude, energia = prof("Saúde", itens=["Saúde pública"]), prof("Energia", itens=["Energia solar"])
    e1 = {"nome": "Saúde", "status": "aberto", "data_encerramento": "2026-12-30", "link": "1"}
    e2 = {"nome": "Energia", "status": "aberto", "data_encerramento": "2026-12-30", "link": "2"}
    k = matcher.text_key
    vectors = {
        k(gen.texto): [0.7, 0.7], k(saude.texto): [1.0, 0.05], k(energia.texto): [0.05, 1.0],
        k(matcher.edital_text(e1)): [1.0, 0.1], k(matcher.edital_text(e2)): [0.1, 1.0],
    }
    recs = {r.edital["link"]: [i.professor.nome for i in r.indicacoes]
            for r in matcher.recommend([e1, e2], [gen, saude, energia], vectors, TODAY)}
    assert recs == {"1": ["Saúde"], "2": ["Energia"]}


def test_single_new_edital_uses_the_reference_for_centering(monkeypatch):
    monkeypatch.setenv("RECOMENDACAO_LIMITE_MINIMO", "0.1")
    monkeypatch.setenv("RECOMENDACAO_DESVIOS", "1")
    saude, energia = prof("Saúde", itens=["Saúde pública"]), prof("Energia", itens=["Energia solar"])
    e1 = {"nome": "Saúde", "status": "aberto", "data_encerramento": "2026-12-30", "link": "1"}
    e2 = {"nome": "Energia", "status": "aberto", "data_encerramento": "2026-12-30", "link": "2"}
    k = matcher.text_key
    vectors = {k(saude.texto): [1.0, 0.05], k(energia.texto): [0.05, 1.0],
               k(matcher.edital_text(e1)): [1.0, 0.1], k(matcher.edital_text(e2)): [0.1, 1.0]}
    assert matcher.recommend([e1], [saude, energia], vectors, TODAY) == []  # sem referência, zera
    rec = matcher.recommend([e1], [saude, energia], vectors, TODAY, reference=[e1, e2])
    assert [i.professor.nome for i in rec[0].indicacoes] == ["Saúde"]


@pytest.mark.parametrize(
    "titulacao, minima, esperado",
    [
        ("doutorado", "doutorado", True),
        ("mestrado", "doutorado", False),
        ("mestrado", "", True),
        (None, "doutorado", True),
        (None, "", True),
    ],
)
def test_degree_ok(titulacao, minima, esperado):
    assert matcher.degree_ok(prof(titulacao=titulacao), minima) == esperado


def test_edital_eligibility():
    base = {"status": "aberto"}
    assert matcher.eligible_edital({**base, "data_encerramento": "2026-12-03"}, TODAY, 3)
    assert not matcher.eligible_edital({**base, "data_encerramento": "2026-12-02"}, TODAY, 3)
    assert matcher.eligible_edital({**base, "modalidade": "fluxo-contínuo"}, TODAY, 3)
    assert not matcher.eligible_edital({"status": "encerrado", "data_encerramento": "2027-01-01"}, TODAY, 3)


def test_weekly_workflow():
    with open(".github/workflows/run_recomendacao_weekly.yml", encoding="utf-8") as handle:
        text = handle.read()
    assert 'cron: "0 11 * * 1"' in text and "workflow_dispatch:" in text
    for secret in ("GEMINI_API_KEY", "RECOMENDACAO_SLACK_WEBHOOK_URL"):
        assert f"secrets.{secret}" in text
    assert "TELEGRAM" not in text
    for path in ("registry/recomendacoes_enviadas.json", "registry/embeddings_cache.json",
                 "registry/horizon_researchers_serra.json"):
        assert path in text
    assert "group: data-commit-${{ github.ref }}" in text


def test_a_tag_needs_half_of_its_words():
    p = prof(itens=[])
    p.temas = ["Processamento de Linguagem Natural", "Hierarquia de gênero"]
    assert matcher.common_themes(p, {"nome": "Agrofloresta e recursos naturais", "descrição": "solo natural"}) == []
    assert matcher.common_themes(p, {"nome": "Violência de gênero", "descrição": ""}) == ["Hierarquia de gênero"]


def test_no_evidence_no_recommendation(monkeypatch):
    monkeypatch.setenv("RECOMENDACAO_LIMITE_MINIMO", "0.1")
    a, c = prof("A", itens=["Robótica"]), prof("C", itens=["Química"])
    e1 = {"nome": "Agricultura", "status": "aberto", "data_encerramento": "2026-12-30", "link": "x"}
    e2 = {"nome": "Outro", "status": "aberto", "data_encerramento": "2026-12-30", "link": "y"}
    k = matcher.text_key
    vectors = {k(a.texto): [1.0, 0.0], k(c.texto): [0.0, 1.0],
               k(matcher.edital_text(e1)): [1.0, 0.0], k(matcher.edital_text(e2)): [0.0, 1.0]}
    assert matcher.recommend([e1], [a, c], vectors, TODAY, reference=[e1, e2]) == []


def test_default_max_professors_is_8(monkeypatch):
    assert matcher.DEFAULT_MAX_PROFESSORS == 8
    monkeypatch.delenv("RECOMENDACAO_MAX_PROFESSORES", raising=False)
    monkeypatch.setenv("RECOMENDACAO_LIMITE_MINIMO", "0.1")
    monkeypatch.setenv("RECOMENDACAO_DESVIOS", "0.1")

    profs = []
    for idx in range(10):
        p = prof(f"Prof {idx:02d}", itens=[])
        p.projetos = [
            ProjectRef(titulo=f"IA para saúde clínica {idx}", papel="coordena", ano_inicio=2025, ano_fim=2027),
            ProjectRef(titulo="Outro projeto sem relação", papel="coordena", ano_inicio=2020, ano_fim=2021),
        ]
        profs.append(p)
    other = prof("Químico", itens=["Química orgânica"])
    e1 = {"nome": "IA e dados para saúde", "status": "aberto", "data_encerramento": "2026-12-30", "link": "1"}
    e2 = {"nome": "Química pura", "status": "aberto", "data_encerramento": "2026-12-30", "link": "2"}
    k = matcher.text_key
    vectors = {k(other.texto): [0.0, 1.0], k(matcher.edital_text(e1)): [1.0, 0.0], k(matcher.edital_text(e2)): [0.0, 1.0]}
    for p in profs:
        vectors[k(p.texto)] = [1.0, 0.0]

    recs = matcher.recommend([e1], profs + [other], vectors, TODAY, reference=[e1, e2])
    assert len(recs) == 1 and len(recs[0].indicacoes) == 8
    assert [p.titulo for p in recs[0].indicacoes[0].projetos_relevantes] == ["IA para saúde clínica 0"]
    monkeypatch.setenv("RECOMENDACAO_MAX_PROFESSORES", "3")
    assert len(matcher.recommend([e1], profs + [other], vectors, TODAY, reference=[e1, e2])[0].indicacoes) == 3


def test_relevant_articles_keep_the_two_closest():
    p = prof(itens=[])
    p.artigos = ["Robótica móvel", "Violência de gênero nas escolas", "Gênero e violência doméstica no ES", "Química"]
    edital = {"nome": "Chamada sobre violência de gênero e escolas", "descrição": ""}
    assert matcher.relevant_articles(p, edital) == ["Violência de gênero nas escolas", "Gênero e violência doméstica no ES"]


def test_an_article_alone_is_enough_evidence(monkeypatch):
    monkeypatch.setenv("RECOMENDACAO_LIMITE_MINIMO", "0.1")
    monkeypatch.setenv("RECOMENDACAO_DESVIOS", "0.5")
    autor, outro = prof("Autor", itens=[]), prof("Outro", itens=["Química"])
    autor.artigos = ["Robótica móvel para inspeção"]
    e1 = {"nome": "Robótica móvel", "status": "aberto", "data_encerramento": "2026-12-30", "link": "x"}
    e2 = {"nome": "Química", "status": "aberto", "data_encerramento": "2026-12-30", "link": "y"}
    k = matcher.text_key
    vectors = {k(autor.texto): [1.0, 0.0], k(outro.texto): [0.0, 1.0],
               k(matcher.edital_text(e1)): [1.0, 0.0], k(matcher.edital_text(e2)): [0.0, 1.0]}
    rec = matcher.recommend([e1], [autor, outro], vectors, TODAY, reference=[e1, e2])[0]
    assert [i.professor.nome for i in rec.indicacoes] == ["Autor"]
    assert rec.indicacoes[0].artigos_relevantes == ["Robótica móvel para inspeção"]
    assert not hasattr(rec, "grupos")
