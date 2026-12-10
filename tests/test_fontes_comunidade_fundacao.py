"""
Fundação da spec 015 (fontes da comunidade): origem copiada para o JSON e
validade longa das recusas "prazo encerrado" por fluxo.
"""

import functools
from datetime import date
from types import SimpleNamespace

from src import rejection_store
from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.extraction_prompts import map_to_domain
from src.domain.models import EditalDomain, RawEdital
from src.flows import common

TODAY = date(2026, 12, 10)
ORIGIN = {
    "dominio": "www.ufmg.br",
    "instituicao": "UFMG",
    "pagina_editais": "https://www.ufmg.br/prpq/editais/",
}


class FakeAI:
    def __init__(self, deadline="2027-01-20"):
        self.deadline = deadline

    def extract_from_text(self, text, filename, check_theme=False, visual_documents=None):
        return map_to_domain({
            "nome": "Edital PRPq 08/2026 PROBIC", "descrição": "Bolsas de iniciação científica.",
            "orgão_fomento": "UFMG", "categoria": "pesquisa", "status": "aberto",
            "data_abertura": "", "data_encerramento": self.deadline,
            "cronograma": [{"evento": "Encerramento", "data": self.deadline}], "tags": ["bolsa"],
        })

    def extract_from_pdf(self, pdf_bytes, filename, check_theme=False):
        return self.extract_from_text("", filename, check_theme)

    def classify_document_titles(self, titles):
        return {}

    def categorize_finep_by_description(self, description):
        return ""

    def read_eligibility(self, text, filename, finep=False):
        return {}


def raw(community_source=None):
    return RawEdital(
        title="Edital PRPq 08/2026", url="https://www.ufmg.br/prpq/edital-08.pdf",
        pdf_text="Edital de bolsas de iniciação científica com prazo.",
        raw_tags=["indicação da comunidade"], raw_fonte_key="comunidade",
        community={"orgao": "UFMG", "prazo": "", "issue": "21"},
        community_source=community_source,
    )


def test_normalizer_copies_the_community_source():
    edital = EditalNormalizer(extraction_service=FakeAI(), today=TODAY).process(raw(dict(ORIGIN)))
    assert edital.fonte_key == "comunidade"
    assert edital.fonte_comunidade == ORIGIN


def test_normalizer_leaves_it_empty_for_other_items():
    edital = EditalNormalizer(extraction_service=FakeAI(), today=TODAY).process(raw())
    assert edital.fonte_comunidade is None


# ---- validade das recusas "prazo encerrado" ------------------------------------


class Transform:
    def __init__(self, rejections):
        self.rejections = rejections
        self.deferred = []

    def process(self, item):
        return None


def run(tmp_path, monkeypatch, spec):
    path = str(tmp_path / "rejected.json")
    monkeypatch.setattr(rejection_store, "record",
                        functools.partial(rejection_store.record, path=path, today=TODAY))
    monkeypatch.setattr(rejection_store, "get_active_keys",
                        functools.partial(rejection_store.get_active_keys, path=path, today=TODAY))
    items = [RawEdital(title="a", url="https://x.br/a"), RawEdital(title="b", url="https://x.br/b")]
    common.run_standard_pipeline(
        spec,
        lambda seen: SimpleNamespace(read=lambda: list(items), last_listing_count=2),
        transform=Transform({
            "https://x.br/a": "prazo encerrado em 2026-01-10",
            "https://x.br/b": "fora do tema: concurso público",
        }),
        sink=SimpleNamespace(write=lambda valid: {}),
        processed_index_path=str(tmp_path / "processed.json"),
    )
    return rejection_store._load(path)[spec.fonte_key]


def test_closed_rejection_uses_the_flow_ttl(tmp_path, monkeypatch):
    spec = common.FlowSpec("fontes_comunidade", "Fontes da comunidade", closed_rejection_ttl_days=365)
    saved = run(tmp_path, monkeypatch, spec)
    assert saved["https://x.br/a"]["valida_ate"] == "2027-12-10"
    assert saved["https://x.br/b"]["valida_ate"] == "2026-12-17"


def test_flow_spec_without_ttl_keeps_the_default(tmp_path, monkeypatch):
    saved = run(tmp_path, monkeypatch, common.FlowSpec("conif", "CONIF"))
    assert saved["https://x.br/a"]["valida_ate"] == "2026-12-17"
    assert saved["https://x.br/b"]["valida_ate"] == "2026-12-17"


def test_pipeline_result_keeps_the_agency_of_persisted_items(tmp_path, monkeypatch):
    monkeypatch.setattr(rejection_store, "get_active_keys", lambda *a, **k: set())
    item = RawEdital(title="a", url="https://x.br/a")
    domain = EditalDomain(
        nome="EDITAL A", descrição="d", orgão_fomento="UFMG", categoria="pesquisa", status="aberto",
        data_abertura="", data_encerramento="2027-01-01", link=item.url, cronograma=[], tags=[],
    )
    result = common.run_standard_pipeline(
        common.FlowSpec("conif", "CONIF"),
        lambda seen: SimpleNamespace(read=lambda: [item], last_listing_count=1),
        transform=SimpleNamespace(process=lambda raw_item: domain, rejections={}, deferred=[]),
        sink=SimpleNamespace(write=lambda valid: {d.link: d for d in valid}),
        processed_index_path=str(tmp_path / "processed.json"),
    )
    assert result.agencies == {"https://x.br/a": "UFMG"}


def test_extra_stats_enter_the_flow_stats_line(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rejection_store, "get_active_keys", lambda *a, **k: set())
    common.run_standard_pipeline(
        common.FlowSpec("conif", "CONIF"),
        lambda seen: SimpleNamespace(read=lambda: [], last_listing_count=0),
        processed_index_path=str(tmp_path / "processed.json"),
        transform=SimpleNamespace(process=lambda raw_item: None),
        sink=SimpleNamespace(write=lambda valid: {}),
        extra_stats=lambda source: {"sources_failed": "x.br:vazia", "deferred_by_cap": 2},
    )
    assert "[flow-stats] raw=0 new=0 fontes_falha=x.br:vazia adiados_teto=2" in capsys.readouterr().out


# ---- campo novo do formulário (T024) ----------------------------------------------


def _body(page_answer):
    return (
        "### Link oficial do edital\nhttps://www.ufmg.br/prpq/edital-08.pdf\n\n"
        "### Órgão de fomento / Instituição\nUFMG\n\n"
        "### Prazo de encerramento\n_No response_\n\n"
        f"### Página de editais da instituição (opcional)\n{page_answer}\n\n"
        "### Observações\n_No response_"
    )


def test_form_field_with_the_listing_page():
    from src.components.sources.comunidade_source import parse_indicacao

    fields = parse_indicacao(_body("https://www.ufmg.br/prpq/editais/"))
    assert fields["pagina_editais"] == "https://www.ufmg.br/prpq/editais/"
    assert fields["link"] == "https://www.ufmg.br/prpq/edital-08.pdf"


def test_form_field_without_answer_or_missing():
    from src.components.sources.comunidade_source import parse_indicacao

    assert parse_indicacao(_body("_No response_"))["pagina_editais"] == ""
    old_form = "### Link oficial do edital\nhttps://x.br/e.pdf\n\n### Observações\n_No response_"
    assert parse_indicacao(old_form)["pagina_editais"] == ""


# ---- filtro de tema por palavra inteira (achado da validação real) ------------------


def test_request_for_scholarship_is_not_a_tender():
    from src.components.transforms.theme_filter import off_topic_term

    # Trecho real do Edital PRPq 08/2026 (PROBIC/UFMG): "solicitação" contém "licitação".
    text = ("A Pró-Reitoria de Pesquisa (PRPq) da UFMG torna público o presente Edital de abertura das "
            "inscrições para solicitação de bolsas do Programa Institucional de Bolsas de Iniciação Científica")
    assert off_topic_term("Edital PRPq 08/2026", text) is None


def test_real_off_topic_terms_still_match():
    from src.components.transforms.theme_filter import off_topic_term

    assert off_topic_term("Licitação nº 3/2026", "") == "licitação"
    assert off_topic_term("", "Edital de concurso público para professor") == "concurso público"
    assert off_topic_term("", "Pregão eletrônico 12/2026") == "pregão eletrônico"


# ---- correções do teste real com as issues #21–#23 (10/12/2026) ---------------------

FAPESP_REDIRECT = (
    '<!DOCTYPE html><html><head><meta charset="utf-8"/><title>Redirect</title>'
    "<meta http-equiv=\"refresh\" content=\"0; URL='https://fapesp.br/comunicarciencia'\"/>"
    "</head><body></body></html>"
)


def test_meta_refresh_target():
    from src.components.sources.listing_links import meta_refresh_target

    assert meta_refresh_target(FAPESP_REDIRECT, "https://fapesp.br/18498") == "https://fapesp.br/comunicarciencia"
    relative = '<meta http-equiv="Refresh" content="5;url=/editais/">'
    assert meta_refresh_target(relative, "https://x.edu.br/a") == "https://x.edu.br/editais/"
    assert meta_refresh_target("<html><title>Edital</title></html>", "https://x.edu.br/") is None


def test_default_fetch_follows_meta_refresh(monkeypatch):
    from src.components.sources import comunidade_source

    pages = {
        "https://fapesp.br/18498": FAPESP_REDIRECT,
        "https://fapesp.br/comunicarciencia": "<html><title>Edital Comunicar Ciência</title><p>Prazo 06/01/2027</p></html>",
    }

    def get(url, timeout, headers):
        return SimpleNamespace(
            content=pages[url].encode(), headers={"content-type": "text/html"}, raise_for_status=lambda: None
        )

    monkeypatch.setattr(comunidade_source.requests, "get", get)
    pdf, text, title = comunidade_source.default_fetch("https://fapesp.br/18498")
    assert pdf is None and title == "Edital Comunicar Ciência" and "06/01/2027" in text


def test_listing_fetcher_follows_meta_refresh():
    from src.components.sources.fontes_comunidade_source import ListingFetcher

    fetcher = ListingFetcher()
    pages = {"https://fapesp.br/18498": FAPESP_REDIRECT, "https://fapesp.br/comunicarciencia": "<p>lista</p>"}
    fetcher._get = pages.__getitem__
    assert fetcher("https://fapesp.br/18498") == "<p>lista</p>"


def test_listing_pages_are_not_candidates():
    from src.components.sources.listing_links import candidate_links

    # Trechos reais da FAPESC (fapesc.sc.gov.br/chamadas-abertas/).
    html = (
        '<a href="https://fapesc.sc.gov.br/chamadas-em-andamento/">CHAMADAS EM ANDAMENTO</a>'
        '<a href="https://fapesc.sc.gov.br/category/chamadas-abertas/">Todas chamadas abertas</a>'
        '<a href="https://fapesc.sc.gov.br/edital-suplementar-fapesc-n-o-66-2025-programa-horizonte-europa-2026-2027/">'
        "EDITAL SUPLEMENTAR FAPESC N.º 66/2025 PROGRAMA HORIZONTE EUROPA (2026–2027)</a>"
    )
    links = candidate_links(html, "https://fapesc.sc.gov.br/chamadas-abertas/")
    assert [link["texto"][:30] for link in links] == ["EDITAL SUPLEMENTAR FAPESC N.º "]


def test_optional_suffix_in_form_headings():
    from src.components.sources.comunidade_source import parse_indicacao

    body = (
        "### Link oficial do edital\n\nhttps://fapesp.br/18498\n\n"
        "### Órgão de fomento / Instituição\n\nFAPESP\n\n"
        "### Prazo de encerramento (opcional)\n\n06/01/2027\n\n"
        "### Observações (opcional)\n\nTeste.\n"
    )
    fields = parse_indicacao(body)
    assert (fields["prazo"], fields["observacoes"], fields["orgao"]) == ("06/01/2027", "Teste.", "FAPESP")


def test_source_institution_comes_from_the_form():
    from pathlib import Path

    from src.flows.ingest_comunidade_flow import _promote_one

    html = (Path(__file__).parent / "fixtures" / "fontes_comunidade" / "lista_simples.html").read_text(encoding="utf-8")
    ai = SimpleNamespace(confirm_listing_page=lambda url, title, texts: {"e_lista_de_editais": True, "motivo": ""})
    data = {}
    entry = _promote_one(
        data,
        "https://www.ufmg.br/prpq/wp-content/uploads/2026/11/Edital-09_2026-PIC-JR-FAPEMIG-suplementar.pdf",
        {"orgao": "UFMG – Pró-Reitoria de Pesquisa", "pagina_editais": "https://www.ufmg.br/prpq/editais/"},
        22, "FAPEMIG", ai, lambda url: html, TODAY,
    )
    assert entry["instituicao"] == "UFMG – Pró-Reitoria de Pesquisa"
    entry = _promote_one(
        {}, "https://www.ufmg.br/prpq/x.pdf", {"orgao": "", "pagina_editais": "https://www.ufmg.br/prpq/editais/"},
        22, "FAPEMIG", ai, lambda url: html, TODAY,
    )
    assert entry["instituicao"] == "FAPEMIG"


# ---- regra de tema da comunidade = referência das fontes próprias (10/12/2026) ------


def test_theme_rule_accepts_what_the_portal_already_publishes():
    from src.components.transforms.extraction_prompts import build_extraction_prompt

    prompt = build_extraction_prompt("Chamada para submissão de capítulos", check_theme=True)
    for accepted in ("publicação acadêmica", "capacitação de docentes", "convênios", "subvenção a empresas"):
        assert accepted in prompt
    for refused in ("concurso público", "licitação", "vaga de emprego ou estágio"):
        assert refused in prompt
    assert '"e_fomento": true ou false' in prompt
    assert "e_fomento" not in build_extraction_prompt("Edital FAPES")
