"""Confirmação de página de editais pela IA (spec 015): prompt curto e resposta validada."""

import json
from types import SimpleNamespace

import pytest

from src.components.transforms import extraction_prompts as ep
from src.components.transforms.extraction_service import AIUnavailableError, UnavailableExtractionService
from src.components.transforms.gemini_client import GeminiExtractionService


def test_prompt_is_short():
    texts = [f"Edital {i}/2026 – " + "x" * 300 for i in range(60)]
    prompt = ep.build_listing_prompt("https://www.ufmg.br/prpq/editais/", "Pró-Reitoria de Pesquisa", texts)
    link_lines = [line for line in prompt.splitlines() if line.startswith("- ")]
    assert len(link_lines) == ep.LISTING_MAX_LINKS
    assert all(len(line) <= ep.LISTING_MAX_LINK_CHARS + 2 for line in link_lines)
    assert "https://www.ufmg.br/prpq/editais/" in prompt and "e_lista_de_editais" in prompt


@pytest.mark.parametrize(
    "data, expected",
    [
        ({"e_lista_de_editais": True, "motivo": "lista de editais da PRPq"}, (True, "lista de editais da PRPq")),
        ({"e_lista_de_editais": False, "motivo": "notícia"}, (False, "notícia")),
        ({"e_lista_de_editais": "sim"}, (False, "resposta inválida")),
        ({"motivo": "x"}, (False, "resposta inválida")),
        (None, (False, "resposta inválida")),
        ([True], (False, "resposta inválida")),
    ],
)
def test_parse_listing_response(data, expected):
    parsed = ep.parse_listing_response(data)
    assert (parsed["e_lista_de_editais"], parsed["motivo"]) == expected


class FakeModels:
    def __init__(self, text):
        self.text, self.calls = text, []

    def generate_content(self, model, contents, config=None):
        self.calls.append(contents)
        return SimpleNamespace(text=self.text, candidates=[])


def service_answering(text):
    models = FakeModels(text)
    service = GeminiExtractionService(
        client=SimpleNamespace(models=models), clock=lambda: 0.0, sleep=lambda _s: None
    )
    return service, models


def test_gemini_confirms_with_one_call():
    service, models = service_answering(json.dumps({"e_lista_de_editais": True, "motivo": "lista"}))
    answer = service.confirm_listing_page("https://www.ufmg.br/prpq/editais/", "PRPq", ["Edital 08/2026"])
    assert answer == {"e_lista_de_editais": True, "motivo": "lista"}
    assert len(models.calls) == 1 and "Edital 08/2026" in models.calls[0]


def test_gemini_broken_json_is_no():
    service, _ = service_answering("{quebrado")
    assert service.confirm_listing_page("https://x.br/", "", []) == {
        "e_lista_de_editais": False, "motivo": "resposta inválida"
    }


def test_unavailable_service_raises():
    with pytest.raises(AIUnavailableError):
        UnavailableExtractionService("sem chave").confirm_listing_page("https://x.br/", "", [])
