"""IA simulada da geração de scrapers (spec 022): respostas programadas e prompts registrados."""

from typing import List, Union

from src.components.transforms.extraction_service import AIUnavailableError
from tests.fakes.fake_extraction_ai import FakeExtractionAI


class FakeScraperAI:
    """
    `respostas` é a sequência devolvida por `generate_text`, uma por chamada: um texto, ou uma exceção
    (`AIUnavailableError`, erro 503…), que é levantada. Esgotada, repete a última. `confirm_listing_page`
    devolve `e_lista` (confirmação da página, usada na descoberta).
    """

    def __init__(self, respostas: List[Union[str, Exception]], e_lista: bool = True):
        self.respostas = list(respostas)
        self.e_lista = e_lista
        self.prompts: List[str] = []
        self.systems: List[str] = []
        # A mesma IA também lê os editais do relatório e confirma páginas.
        self.extraction = FakeExtractionAI()

    def generate_text(self, prompt: str, system: str = "") -> str:
        self.prompts.append(prompt)
        self.systems.append(system)
        item = self.respostas.pop(0) if len(self.respostas) > 1 else self.respostas[0]
        if isinstance(item, Exception):
            raise item
        return item

    def confirm_listing_page(self, url, title, link_texts):
        return {"e_lista_de_editais": self.e_lista, "motivo": "teste"}

    def extract_from_pdf(self, pdf_bytes, filename, check_theme=False):
        return self.extraction.extract_from_pdf(pdf_bytes, filename, check_theme)

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        return self.extraction.extract_from_text(text, filename, check_theme, visual_documents)

    def classify_document_titles(self, titles):
        return {}

    def categorize_finep_by_description(self, description):
        return ""

    def read_eligibility(self, text, filename, finep=False):
        return {}

    @property
    def calls(self) -> int:
        return len(self.prompts)


def unavailable() -> AIUnavailableError:
    return AIUnavailableError("sem cota")
