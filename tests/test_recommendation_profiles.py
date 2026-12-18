"""Perfis das pessoas a partir do Horizon ETL (spec 012; spec 020: só dados da pessoa e só quem tem Lattes)."""

import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest
import requests

from src.recommendation import horizon_profiles as hp

FIXTURES = Path(__file__).parent / "fixtures" / "recomendacao"


def records():
    return json.loads((FIXTURES / "professores.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "education, esperado",
    [
        ([{"degree": "Doutorado", "course_name": "Química", "end_year": 2010}], ("doutorado", "Química")),
        ([{"degree": "Mestrado profissional", "course_name": "Ensino", "end_year": 2018}], ("mestrado", "Ensino")),
        ([{"degree": "Mestrado", "course_name": "A", "end_year": 2010},
          {"degree": "Doutorado", "course_name": "B", "end_year": None}], ("mestrado", "A")),
        ([{"degree": "Curso técnico/profissionalizante", "course_name": "Mecânica", "end_year": 2000}],
         ("ensino_medio", "Mecânica")),
        ([], (None, "")),
    ],
)
def test_degree_of(education, esperado):
    assert hp.degree_of(education) == esperado


def test_campus_filter_and_profiles():
    profs = hp.professors_from_records(records(), "Serra")
    # Diego Rocha (sem Lattes) e Fábio Outro (Vitória) ficam de fora.
    assert [p.nome for p in profs] == ["Ana Souza", "Bruno Lima", "Carla Mendes", "Elisa Prado"]
    assert hp.without_lattes(records(), "Serra") == ["Diego Rocha"]
    ana = profs[0]
    assert ana.titulacao == "doutorado" and ana.curso_titulacao == "Sociologia" and ana.tem_lattes
    # As tags são a base do perfil (pedido do responsável, 27/11/2026).
    assert ana.texto.startswith("Temas: Sociologia") and "Projetos: Observatório da violência de gênero no ES" in ana.texto
    assert len(ana.hash) == 64
    assert dict(zip(ana.itens, ana.tipos_itens)) == {
        "Observatório da violência de gênero no ES": "projeto",
        "Violência doméstica e políticas públicas no Espírito Santo": "artigo",
    }
    assert ana.artigos == ["Violência doméstica e políticas públicas no Espírito Santo"]
    # Nada do grupo "Estudos de Gênero" entra no perfil (spec 020).
    assert "Estudos de Gênero" not in ana.texto and "Grupos de pesquisa" not in ana.texto


def test_profile_text_is_capped():
    record = {"name": "X", "campus": {"name": "Serra"}, "resume": "a" * 10000}
    assert len(hp.build_professor(record).texto) == hp.PROFILE_MAX_CHARS


def _zip(data):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(hp.RESEARCHERS_MEMBER, json.dumps(data))
    return buffer.getvalue()


class FakeSession:
    def __init__(self, content=None, error=None):
        self.content, self.error = content, error

    def get(self, url, timeout):
        if self.error:
            raise self.error
        response = requests.Response()
        response.status_code, response._content = 200, self.content
        return response


def test_download_reads_researchers_and_projects():
    data = hp.download_researchers("https://x", session=FakeSession(_zip(records())))
    assert data == {"researchers": records(), "initiatives": []}


def test_tags_come_from_the_person_and_projects_never_from_groups():
    record = {"name": "Com Lattes", "campus": {"name": "Serra"}, "resume": "Professora de letras.",
              "knowledge_areas": [{"name": "Educação"}],
              "initiatives": [{"id": 7, "name": "Correção automática de redações"}],
              "research_groups": [{"id": 3, "name": "Estudos comparatistas", "knowledge_areas": [{"name": "Literatura"}],
                                   "description": "Grupo de literatura."}]}
    initiatives = [{"id": 7, "description": "Usa modelos de linguagem.",
                    "knowledge_areas": [{"name": "Processamento de Linguagem Natural"}, {"name": "Educação"}]}]
    prof = hp.professors_from_records([record], "Serra", initiatives)[0]
    assert prof.temas == ["Educação", "Processamento de Linguagem Natural"]  # a mais frequente primeiro
    assert prof.texto.startswith("Temas: Educação; Processamento de Linguagem Natural")
    assert "Usa modelos de linguagem." in prof.texto
    for group_data in ("Literatura", "Grupo de literatura.", "Estudos comparatistas"):
        assert group_data not in prof.texto and group_data not in prof.itens


def test_good_download_saves_the_reserve_and_failure_uses_it(tmp_path):
    ok = lambda: hp.download_researchers("https://x", session=FakeSession(_zip(records())))
    profs, origem = hp.load_professors(str(tmp_path), date(2026, 11, 30), ok, "Serra")
    assert origem == hp.ORIGIN_HORIZON and len(profs) == 4
    assert (tmp_path / hp.RESERVE_FILENAME).exists()

    def fails():
        raise requests.ConnectionError("fora do ar")

    profs2, origem2 = hp.load_professors(str(tmp_path), date(2026, 12, 7), fails, "Serra")
    assert origem2 == hp.ORIGIN_RESERVE and [p.nome for p in profs2] == [p.nome for p in profs]


def test_failure_without_reserve_gives_nothing(tmp_path):
    def fails():
        raise requests.ConnectionError("fora do ar")

    assert hp.load_professors(str(tmp_path), date(2026, 11, 30), fails, "Serra") == ([], hp.ORIGIN_NONE)


def test_text_repairs_from_the_real_preview():
    assert hp.fix_text("InovaÃ§Ã£o e saÃºde") == "Inovação e saúde"
    assert hp.clean_course("Curso de Doutorado em Educação") == "Educação"
    assert hp.clean_course("Doctorado en Educacion") == "Educacion"


def test_project_refs_and_reserve_with_ignored_names(tmp_path):
    editorial = json.loads((FIXTURES / "editorial_fixtures.json").read_text(encoding="utf-8"))
    record = {
        "name": "Gabriel Tozatto Zago",
        "campus": {"name": "Serra"},
        "resume": "Pesquisador em IA explicável aplicada à saúde.",
        "initiatives": [{"id": 101, "name": editorial["initiatives"][0]["name"]}],
        "research_groups": [{"id": 201, "name": editorial["groups"][0]["name"]}],
    }
    sem_lattes = {"name": "Jefferson O. Andrade", "campus": {"name": "Serra"}, "initiatives": []}
    payload = {"researchers": [record, sem_lattes], "initiatives": editorial["initiatives"]}
    profs, ignored, origin = hp.load_profiles(str(tmp_path), date(2026, 11, 30), lambda: payload, "Serra")
    assert origin == hp.ORIGIN_HORIZON and [p.nome for p in profs] == ["Gabriel Tozatto Zago"]
    assert ignored == ["Jefferson O. Andrade"]
    proj = profs[0].projetos[0]
    assert proj.papel == "coordena" and proj.ano_inicio == 2025 and proj.ano_fim == 2028
    saved = json.loads((tmp_path / hp.RESERVE_FILENAME).read_text(encoding="utf-8"))
    assert "grupos" not in saved and saved["ignorados_sem_lattes"] == ["Jefferson O. Andrade"]

    def fails():
        raise requests.ConnectionError("offline")

    profs_res, ignored_res, origin_res = hp.load_profiles(str(tmp_path), date(2026, 12, 7), fails, "Serra")
    assert origin_res == hp.ORIGIN_RESERVE
    assert profs_res[0].projetos[0].ano_inicio == 2025 and ignored_res == ["Jefferson O. Andrade"]


def test_old_reserve_with_groups_and_without_lattes_loads_cleanly(tmp_path):
    reserve = tmp_path / hp.RESERVE_FILENAME
    old_payload = {
        "baixado_em": "2026-11-23",
        "campus": "Serra",
        "professores": [
            {
                "nome": "Ana Souza",
                "campus": "Serra",
                "titulacao": "doutorado",
                "curso_titulacao": "Sociologia",
                "tem_lattes": True,
                "itens": ["Observatório"],
                "texto": "Temas: Sociologia",
                "hash": "abc",
                "temas": ["Sociologia"],
                "tipos_itens": ["projeto"],
            },
            {
                "nome": "Diego Rocha", "campus": "Serra", "titulacao": None, "curso_titulacao": "",
                "tem_lattes": False, "itens": [], "texto": "Temas: Agronomia", "hash": "d",
            },
        ],
        "grupos": [{"nome": "LEDS", "sigla": "LEDS", "campus": "Serra"}],
    }
    reserve.write_text(json.dumps(old_payload, ensure_ascii=False), encoding="utf-8")

    def fails():
        raise requests.ConnectionError("offline")

    profs, ignored, origin = hp.load_profiles(str(tmp_path), date(2026, 11, 30), fails, "Serra")
    assert origin == hp.ORIGIN_RESERVE
    assert len(profs) == 1 and profs[0].projetos == [] and profs[0].resumo == "" and profs[0].artigos == []
    assert ignored == ["Diego Rocha"]
    assert hp.clean_course("Mestrado em Informática") == "Informática"
    assert hp.clean_course("PhD in Computer Science") == "Computer Science"
