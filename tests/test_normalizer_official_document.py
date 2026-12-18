"""O normalizador recusa, com o motivo, o item sem prazo lido só de texto não oficial (spec 023, US2)."""

from datetime import date

import pytest

from src.components.transforms.edital_normalizer import DocumentReadError, EditalNormalizer
from src.components.transforms.extraction_prompts import map_to_domain
from src.components.transforms.publication_rules import REASON_NO_OFFICIAL_DOCUMENT
from src.domain.models import RawEdital

TODAY = date(2026, 12, 17)
URL = "https://www.gov.br/cnpq/pt-br/noticia/chamada-35-2026"


class AI:
    def __init__(self, prazo=""):
        self.prazo = prazo

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        cronograma = [{"evento": "Encerramento das inscrições", "data": self.prazo}] if self.prazo else []
        return map_to_domain({
            "nome": "CHAMADA CNPq Nº 35/2026", "descrição": "Apoio a projetos de pesquisa.", "orgão_fomento": "CNPq",
            "categoria": "pesquisa", "status": "aberto", "data_abertura": "", "data_encerramento": self.prazo,
            "cronograma": cronograma, "tags": ["pesquisa"],
        })

    extract_from_pdf = extract_from_text

    def classify_document_titles(self, titles):
        return {}

    def read_eligibility(self, text, filename, finep=False):
        return {}


def raw(official=True, **kw):
    return RawEdital(title="Chamada CNPq 35/2026", url=URL, pdf_text="Chamada CNPq 35/2026. Inscrições abertas.",
                     community={"orgao": "CNPq", "prazo": "", "issue": ""}, official_document=official, **kw)


def test_a_non_official_text_without_deadline_is_refused_with_the_reason():
    normalizer = EditalNormalizer(extraction_service=AI(), today=TODAY)
    assert normalizer.process(raw(official=False)) is None
    assert normalizer.rejections[URL] == REASON_NO_OFFICIAL_DOCUMENT
    assert URL not in normalizer.continuous_flow


def test_the_official_document_without_deadline_stays_continuous_flow():
    normalizer = EditalNormalizer(extraction_service=AI(), today=TODAY)
    edital = normalizer.process(raw(official=True))
    assert edital.modalidade == "fluxo-contínuo" and normalizer.continuous_flow[URL] == "sem-prazo"
    assert normalizer.rejections == {}


def test_a_non_official_text_with_deadline_is_published_normally():
    normalizer = EditalNormalizer(extraction_service=AI(prazo="2027-03-10"), today=TODAY)
    edital = normalizer.process(raw(official=False))
    assert edital.data_encerramento == "2027-03-10" and (edital.modalidade or "") == ""


def test_a_read_failure_is_never_continuous_flow():
    normalizer = EditalNormalizer(extraction_service=AI(), today=TODAY)
    failed = RawEdital(title="Chamada CNPq 35/2026", url=URL, read_failure="download falhou",
                       community={"orgao": "CNPq", "prazo": "", "issue": ""}, official_document=False)
    with pytest.raises(DocumentReadError):
        normalizer.process(failed)


def test_an_amendment_is_not_touched():
    normalizer = EditalNormalizer(extraction_service=AI(), today=TODAY, keep_amendments=True)
    item = raw(official=False, document_type="alteração", amends={"numero": 35, "ano": 2026})
    assert normalizer.process(item) is not None and normalizer.rejections == {}
