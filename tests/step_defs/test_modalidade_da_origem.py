"""A modalidade só vem de quem leu o edital (spec 023, US3). Acervo real em tmp_path; nada abre rede."""

import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from src import community_complements_store as store
from src.components.transforms.collection_guard import CollectionGuard, reapply_complements
from src.domain.models import EditalDomain

scenarios("../../docs/features/modalidade_da_origem.feature")

ACERVO = Path(__file__).resolve().parents[1] / "fixtures" / "duplicatas" / "acervo"
TODAY = date(2026, 12, 16)
UFES_FILE = "edital_nº_32026_-_apoio_a_grupos_de_pesquisa.json"
LINK = "https://www.exemplo.edu.br/files/edital-3-2026.pdf"


class Env:
    def __init__(self, tmp_path, caplog):
        self.tmp, self.caplog = tmp_path, caplog
        self.output, self.archive = tmp_path / "output", tmp_path / "arquivo"
        self.store_path = str(tmp_path / "complementos.json")
        self.updates = []
        shutil.copytree(ACERVO / "output", self.output)
        shutil.copytree(ACERVO / "arquivo", self.archive)

    def path(self):
        return self.output / UFES_FILE

    def published(self):
        return json.loads(self.path().read_text(encoding="utf-8"))

    def apply(self, updates):
        for caminho, data in updates:
            Path(caminho).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@pytest.fixture
def env(tmp_path, caplog):
    caplog.set_level("INFO")
    return Env(tmp_path, caplog)


@given("the portal collection has the real editais of the fixture")
def collection(env):
    assert env.path().exists()


@given(parsers.parse('the published edital "UFES 3/2026" declared the modality "{modalidade}"'))
def declared(env, modalidade):
    data = env.published()
    data["modalidade"] = modalidade
    env.path().write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@given(parsers.parse('the community brings the edital "UFES 3/2026" with the modality "{modalidade}" and the audience "{publico}"'))
def community_item(env, modalidade, publico):
    data = env.published()
    data.update(link="https://outra.edu.br/edital-3-2026/", fonte_key="comunidade", modalidade=modalidade,
                publico_alvo=[publico], anexos=[])
    env.item = EditalDomain(**data)


@given(parsers.parse('a stored complement of "UFES 3/2026" with the modality "{modalidade}" and the audience "{publico}"'))
def stored(env, modalidade, publico):
    data = store.load(env.store_path)
    store.upsert_complement(data, LINK, env.published()["fonte_key"], TODAY, "https://outra.edu.br/e3",
                            completados={"modalidade": modalidade, "publico_alvo": [publico]})
    store.save(data, env.store_path)


@when("the collection check runs")
def check(env):
    guard = CollectionGuard(str(env.output), str(env.archive), env.store_path, TODAY)
    outcome = guard.check([env.item])
    env.apply(outcome.updates)


@when("the source rewrites the edital and the complements are reapplied")
def reapply(env):
    env.apply(reapply_complements([LINK], str(env.output), str(env.archive), env.store_path, TODAY))


@then(parsers.parse('the published edital "UFES 3/2026" has no modality'))
def no_modality(env):
    assert (env.published().get("modalidade") or "") == ""


@then(parsers.parse('the published edital "UFES 3/2026" has the modality "{modalidade}"'))
def has_modality(env, modalidade):
    assert env.published()["modalidade"] == modalidade


@then(parsers.parse('the published edital "UFES 3/2026" has the audience "{publico}"'))
def has_audience(env, publico):
    assert env.published()["publico_alvo"] == [publico]


@then(parsers.parse('the log says "{text}"'))
def log_says(env, text):
    assert text in env.caplog.text
