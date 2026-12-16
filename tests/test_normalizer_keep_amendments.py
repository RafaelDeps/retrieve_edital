"""Alteração da comunidade passa pelo normalizador quando `keep_amendments` (spec 017)."""

from datetime import date

from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.extraction_prompts import SupportingDocumentError, map_to_domain
from src.domain.models import RawEdital

TODAY = date(2026, 12, 16)


class SaysSupport:
    """A IA lê a retificação e diz que é documento de apoio."""

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        raise SupportingDocumentError(domain=map_to_domain({
            "nome": "RETIFICACAO N 1 DO EDITAL N 3/2026", "descrição": "Prorroga o prazo.",
            "orgão_fomento": "UFES", "categoria": "pesquisa", "status": "aberto", "data_abertura": "",
            "data_encerramento": "2027-03-20", "cronograma": [{"evento": "Inscrições", "data": "2027-03-20"}], "tags": [],
        }))

    extract_from_pdf = None

    def classify_document_titles(self, titles):
        return {}

    def read_eligibility(self, text, filename, finep=False):
        return {}


def raw(amends):
    return RawEdital(
        title="Retificação nº 1 do Edital 3/2026", url="https://u.br/ret1", pdf_text="RETIFICACAO N 1 ao Edital 3/2026",
        document_type="alteração" if amends else "edital", amends=amends,
        community={"orgao": "UFES", "prazo": "", "issue": ""}, raw_fonte_key="fontes_comunidade",
    )


def test_without_the_option_the_amendment_is_refused():
    normalizer = EditalNormalizer(extraction_service=SaysSupport(), today=TODAY)
    assert normalizer.process(raw({"numero": 3, "ano": 2026})) is None
    assert "https://u.br/ret1" in normalizer.rejections


def test_with_the_option_the_amendment_goes_on_with_its_data():
    normalizer = EditalNormalizer(extraction_service=SaysSupport(), today=TODAY, keep_amendments=True)
    domain = normalizer.process(raw({"numero": 3, "ano": 2026}))
    assert domain.amends == {"numero": 3, "ano": 2026}
    assert domain.data_encerramento == "2027-03-20" and "alteração" in domain.tags
    assert normalizer.rejections == {}


def test_the_option_does_not_save_an_edital_the_ai_calls_support():
    normalizer = EditalNormalizer(extraction_service=SaysSupport(), today=TODAY, keep_amendments=True)
    assert normalizer.process(raw(None)) is None
