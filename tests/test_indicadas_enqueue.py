"""Entrada dos pedidos (spec 022): indicação publicada e formulário [Fonte] viram pedido pendente, sem IA nas travas."""

from datetime import date
from pathlib import Path

import pytest
import requests

from src import indicadas_store as store
from src import rejection_store
from src.components.transforms.extraction_service import AIUnavailableError
from src.indicadas import enqueue
from tests.fakes.fake_extraction_ai import FakeExtractionAI

FIXTURES = Path(__file__).parent / "fixtures"
LISTA = (FIXTURES / "fontes_comunidade" / "lista_simples.html").read_text(encoding="utf-8")
PAGINA = "https://www.ufmg.br/prpq/editais/"
EXEMPLO = "https://www.ufmg.br/prpq/editais/edital-pibic-2026-2027.pdf"
TODAY = date(2026, 12, 17)


class Issues:
    def __init__(self, *issues):
        self.issues = list(issues)

    def list_open(self):
        return self.issues


def formulario(number, pagina=PAGINA, instituicao="UFMG – PRPq", exemplo=EXEMPLO):
    body = (f"### Página de editais da instituição\n\n{pagina}\n\n### Instituição\n\n{instituicao}\n\n"
            f"### Exemplo de edital dessa página (opcional)\n\n{exemplo or '_No response_'}\n\n"
            "### Tipo de oferta (opcional)\n\n- [X] Pesquisa e bolsas\n\n### Observações (opcional)\n\n_No response_")
    return {"number": number, "title": "[Fonte] UFMG", "body": body, "labels": [{"name": "indicacao-fonte"}]}


class Rede:
    def __init__(self, pages=None, down=()):
        self.pages = {PAGINA: LISTA, **(pages or {})}
        self.down = set(down)

    def __call__(self, url):
        if url in self.down or url not in self.pages:
            raise requests.ConnectionError("fora")
        return self.pages[url]


@pytest.fixture
def paths(tmp_path, monkeypatch):
    rejected = str(tmp_path / "rejected_editais.json")
    return str(tmp_path / "fontes_indicadas.json"), rejected


def _run(paths, issues, ai=None, rede=None, today=TODAY):
    registry, _ = paths
    changed = enqueue.from_source_forms(Issues(*issues), today, registry, ai or FakeExtractionAI(), rede or Rede())
    return changed, store.load(registry)


def test_a_form_issue_becomes_a_pending_request_with_the_confirmed_page(paths):
    changed, data = _run(paths, [formulario(21)])
    pedido = data["pedidos"]["i21"]
    assert changed == 1
    assert (pedido["estado"], pedido["origem"], pedido["tipo"]) == (store.PENDENTE, store.ORIGEM_FORMULARIO, "nova")
    assert pedido["pagina"] == PAGINA and pedido["instituicao"] == "UFMG – PRPq" and pedido["issue"] == 21
    assert data["fontes"] == {}


def test_no_active_source_is_created_and_the_same_issue_is_not_added_twice(paths):
    _run(paths, [formulario(21)])
    changed, data = _run(paths, [formulario(21)])
    assert changed == 0 and len(data["pedidos"]) == 1


@pytest.mark.parametrize(
    "pagina, motivo",
    [
        ("https://www.gov.br/cnpq/pt-br/chamadas", "o portal já lê os editais dessa instituição"),
        ("https://drive.google.com/file/d/1/view", "o link não é a página de uma instituição"),
        ("não é um link", "o link da página não é válido"),
    ],
)
def test_covered_generic_and_invalid_pages_are_refused_before_any_ai(paths, pagina, motivo):
    ai = FakeExtractionAI()
    _, data = _run(paths, [formulario(22, pagina=pagina)], ai=ai)
    pedido = data["pedidos"]["i22"]
    assert pedido["estado"] == store.BARRADO and motivo in pedido["motivo"]
    assert ai.calls == []


def test_a_page_already_requested_is_refused_as_duplicate(paths):
    _, data = _run(paths, [formulario(21), formulario(23, pagina="https://ufmg.br/prpq/editais")])
    assert data["pedidos"]["i21"]["estado"] == store.PENDENTE
    assert data["pedidos"]["i23"]["estado"] == store.BARRADO and "já é acompanhada" in data["pedidos"]["i23"]["motivo"]


def test_a_page_that_is_not_a_list_is_refused_with_the_guidance(paths):
    class NaoLista(FakeExtractionAI):
        def confirm_listing_page(self, url, title, link_texts):
            return {"e_lista_de_editais": False, "motivo": "notícias"}

    _, data = _run(paths, [formulario(24, exemplo="")], ai=NaoLista())
    assert data["pedidos"]["i24"]["estado"] == store.BARRADO and "não parece uma lista de editais" in data["pedidos"]["i24"]["motivo"]


def test_ai_unavailable_writes_nothing_and_the_issue_returns_next_run(paths):
    changed, data = _run(paths, [formulario(25)], ai=FakeExtractionAI(unavailable=True))
    assert changed == 0 and data["pedidos"] == {}


def test_unreachable_page_is_retried_after_3_days_and_refused_on_the_third_attempt(paths):
    rede = Rede(down={PAGINA})
    _, data = _run(paths, [formulario(26, exemplo="")], rede=rede, today=date(2026, 12, 17))
    assert "i26" not in data["pedidos"]
    _, data = _run(paths, [formulario(26, exemplo="")], rede=rede, today=date(2026, 12, 18))  # ainda na espera
    assert "i26" not in data["pedidos"]
    _run(paths, [formulario(26, exemplo="")], rede=rede, today=date(2026, 12, 20))
    _, data = _run(paths, [formulario(26, exemplo="")], rede=rede, today=date(2026, 12, 23))
    pedido = data["pedidos"]["i26"]
    assert pedido["estado"] == store.BARRADO and "não abriu em 3 tentativas" in pedido["motivo"]


def test_the_cap_of_forms_per_run_leaves_the_rest_for_the_next(paths):
    issues = [formulario(30 + n, pagina=f"https://site{n}.org/editais/") for n in range(3)]
    registry, _ = paths
    rede = Rede(pages={f"https://site{n}.org/editais/": LISTA for n in range(3)})
    enqueue.from_source_forms(Issues(*issues), TODAY, registry, FakeExtractionAI(), rede, environ={"INDICADAS_MAX_FORMULARIOS": "2"})
    assert len(store.load(registry)["pedidos"]) == 2


def test_non_form_issues_are_ignored(paths):
    changed, data = _run(paths, [{"number": 5, "title": "[Indicação] X", "body": "", "labels": []}])
    assert changed == 0 and data["pedidos"] == {}


# ---- indicação de edital publicada ---------------------------------------------------------------------


def _published(data, **kw):
    args = dict(link=EXEMPLO, fields={"pagina_editais": PAGINA, "orgao": "UFMG – PRPq"}, issue=40, agency="FAPEMIG",
                extraction_service=FakeExtractionAI(), fetch_html=Rede(), today=TODAY)
    args.update(kw)
    return enqueue.from_published(data, **args)


def test_a_published_indication_becomes_a_pending_request_with_the_form_institution():
    data = store.empty()
    pedido = _published(data)
    assert pedido["estado"] == store.PENDENTE and pedido["origem"] == store.ORIGEM_INDICACAO
    assert pedido["instituicao"] == "UFMG – PRPq" and pedido["pagina"] == PAGINA


def test_a_published_indication_of_a_covered_source_creates_nothing():
    data = store.empty()
    assert _published(data, link="https://www.gov.br/capes/pt-br/edital-1.pdf", fields={"pagina_editais": ""}) is None
    assert data["pedidos"] == {}


def test_without_a_confirmed_page_nothing_is_created():
    data = store.empty()
    assert _published(data, extraction_service=FakeExtractionAI(), fetch_html=Rede(down={PAGINA}),
                      fields={"pagina_editais": PAGINA}) is None


def test_a_published_indication_for_an_already_requested_page_creates_nothing():
    data = store.empty()
    _published(data, issue=40)
    assert _published(data, issue=41) is None and len(data["pedidos"]) == 1
