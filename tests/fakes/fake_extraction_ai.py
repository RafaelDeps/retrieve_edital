"""IA de extração simulada (spec 022): edital aberto por padrão, encerrado ou IA indisponível."""

from src.components.transforms.extraction_prompts import map_to_domain
from src.components.transforms.extraction_service import AIUnavailableError


class FakeExtractionAI:
    def __init__(self, deadline="2027-01-20", unavailable=False, off_topic_filenames=()):
        self.deadline = deadline
        self.unavailable = unavailable
        self.calls = []

    def _answer(self, filename):
        self.calls.append(filename)
        if self.unavailable:
            raise AIUnavailableError("cota diária esgotada")
        n = len(self.calls)
        return map_to_domain({
            "nome": f"Edital de apoio à pesquisa {n}/2026", "descrição": "Apoio a projetos de pesquisa.",
            "orgão_fomento": "", "categoria": "pesquisa", "status": "aberto",
            "data_abertura": "", "data_encerramento": self.deadline,
            "cronograma": [{"evento": "Encerramento das inscrições", "data": self.deadline}],
            "tags": ["pesquisa"],
        })

    def extract_from_pdf(self, pdf_bytes, filename, check_theme=False):
        return self._answer(filename)

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        return self._answer(filename)

    def classify_document_titles(self, titles):
        return {}

    def categorize_finep_by_description(self, description):
        return ""

    def read_eligibility(self, text, filename, finep=False):
        return {}

    def confirm_listing_page(self, url, title, link_texts):
        if self.unavailable:
            raise AIUnavailableError("cota diária esgotada")
        return {"e_lista_de_editais": True, "motivo": "lista de editais"}
