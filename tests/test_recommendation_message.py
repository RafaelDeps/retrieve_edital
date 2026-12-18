"""Rascunho de e-mail em mrkdwn para o Slack (spec 020, contrato slack_message.md)."""

import re
from datetime import date

from src.recommendation import editorial, matcher, message
from src.recommendation.horizon_profiles import Professor, ProjectRef

TODAY = date(2026, 11, 30)
SIGNATURE = editorial.SignatureConfig()
EDITAL = {
    "nome": "Chamada A&B <teste> de Inteligência Artificial",
    "orgão_fomento": "FAPES",
    "fonte_key": "fapes",
    "data_encerramento": "2027-03-04",
    "link": "https://fapes.es.gov.br/e?a=1&b=2",
    "descrição": "Apoio a projetos de IA.",
}


def _person(nome, titulacao="doutorado", curso="Computação", projetos=(), temas=(), artigos=(), porque=""):
    professor = Professor(nome=nome, campus="Serra", titulacao=titulacao, curso_titulacao=curso, tem_lattes=True)
    return matcher.Indicacao(professor, 0.9, projetos_relevantes=list(projetos), temas_em_comum=list(temas),
                             artigos_relevantes=list(artigos), porque=porque)


def _brief(**kwargs):
    values = {"assunto": "Oportunidade FAPES: Chamada de IA", "explicacao": "Financia IA. Serve para docentes."}
    values.update(kwargs)
    return editorial.EditorialBrief(**values)


def _render(indicacoes, edital=EDITAL, brief=None):
    rec = matcher.Recomendacao(edital=edital, indicacoes=indicacoes)
    return message.render_editorial_message(rec, brief or _brief(), TODAY, "Serra", signature=SIGNATURE)


def test_data_is_escaped_and_bold_only_wraps_labels():
    text = _render([_person("<!channel> Ana & Cia", porque="Atua em IA <script>.")])
    assert "<!channel>" not in text
    assert "• *&lt;!channel&gt; Ana &amp; Cia* (Doutorado em Computação) – Atua em IA &lt;script&gt;." in text
    assert "<https://fapes.es.gov.br/e?a=1&amp;b=2|Ver edital>" in text


def test_draft_structure_with_subject_gaps_and_signature():
    text = _render([_person("Ana", porque="Atua em IA.")])
    assert text.startswith("*Assunto:* Oportunidade FAPES: Chamada de IA\n\nPrezados professores e professoras,")
    assert "Financia IA. Serve para docentes.\nFAPES · prazo 04/03/2027 · <https://fapes.es.gov.br/e?a=1&amp;b=2|Ver edital>" in text
    assert "compor a proposta:\n• *Ana*" in text
    assert "até [data]" in text and "em [data/local/link]" in text
    assert text.rstrip().endswith("dppge.serra@ifes.edu.br")
    assert "grupo" not in text.lower() and "confirmar titulação" not in text


def test_fixed_line_with_value_continuous_flow_and_no_deadline():
    continuous = dict(EDITAL, modalidade="fluxo-contínuo", data_encerramento="")
    assert message.fixed_line(continuous, _brief(valor="R$ 1.000,00")).startswith("FAPES · fluxo contínuo · R$ 1.000,00 · <")
    no_deadline = dict(EDITAL, data_encerramento="")
    assert message.fixed_line(no_deadline, _brief()).startswith("FAPES · prazo não informado · <")


def test_fallback_reason_lists_themes_projects_or_article():
    projeto = ProjectRef(titulo="IA na saúde", papel="coordena", ano_inicio=2023, ano_fim=2025)
    text = _render([
        _person("Ana", temas=["Inteligência Artificial", "Saúde"], projetos=[projeto]),
        _person("Bruno", artigos=["Redes neurais para ECG"]),
        _person("Carla", titulacao=None, curso="", temas=["Dados"]),
    ])
    assert '• *Ana* (Doutorado em Computação) – atua em Inteligência Artificial, Saúde; coordenou "IA na saúde" (2023–2025)' in text
    assert '• *Bruno* (Doutorado em Computação) – publicou "Redes neurais para ECG"' in text
    assert "• *Carla* – atua em Dados" in text


def test_split_keeps_blocks_whole_and_numbers_the_parts():
    people = [_person(f"Pessoa {i}", porque=("Atua em inteligência artificial aplicada. " * 4).strip()) for i in range(8)]
    rec = matcher.Recomendacao(edital=EDITAL, indicacoes=people)
    blocks = message.editorial_blocks(rec, _brief(), TODAY, "Serra", SIGNATURE)
    parts = message.split_blocks(blocks, limit=700)
    assert len(parts) > 1
    for i, part in enumerate(parts, 1):
        assert len(part) <= 700
        assert part.endswith(f"(parte {i}/{len(parts)})")
    joined = "\n".join(parts)
    for i in range(8):
        assert len(re.findall(rf"• \*Pessoa {i}\* .*aplicada\.$", joined, flags=re.M)) == 1


def test_delivery_units_one_per_edital_and_reminder_last():
    rec = matcher.Recomendacao(edital=EDITAL, indicacoes=[_person("Ana", porque="Atua em IA.")])
    hz = matcher.Recomendacao(edital=dict(EDITAL, fonte_key="horizon", link="https://hz"), indicacoes=[_person("Bia", temas=["IA"])])
    units = message.build_delivery_units([(rec, _brief())], [(hz, _brief())], [EDITAL], TODAY, "Serra", signature=SIGNATURE)
    assert [u.kind for u in units] == ["edital", "horizon", "reminder"]
    assert units[2].parts[0].startswith("*Lembrete:* editais já recomendados que fecham nos próximos 7 dias:\n• ")
    assert message.build_delivery_units([], [], [], TODAY, "Serra", signature=SIGNATURE) == []


def test_message_limit_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv(message.MESSAGE_LIMIT_ENV, "1500")
    assert message.message_limit() == 1500
    monkeypatch.setenv(message.MESSAGE_LIMIT_ENV, "abc")
    assert message.message_limit() == message.DEFAULT_MESSAGE_LIMIT
