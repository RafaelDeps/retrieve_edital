"""
Regras de publicação: o que é oportunidade de fomento e o que é ruído.

Levantamento de 2026-07-29 sobre os 211 editais em `data/output/`: apenas 47
estavam abertos com prazo futuro. O resto era ruído de três tipos:

- 24 cards de `[ANEXO]`/`[ALTERAÇÃO]` — documentos de um edital, não editais;
- 29 "cascas vazias" — a extração não produziu nada e o normalizer preencheu
  com placeholders (descrição gerada do título, sem cronograma, sem prazo);
- 63 já encerrados, visíveis porque os sources filtram por **ano** e não por
  data: em julho de 2026, um prazo de abril de 2026 ainda passa no filtro.

Estas regras rodam no fim do Transform. Como os fluxos já ignoram item nulo
(`if domain_item:`), rejeitar aqui basta para não publicar — sem alterar os
sete fluxos.
"""

import logging
from dataclasses import dataclass
from datetime import date
from typing import Optional

from src.components.transforms import eligibility_rules
from src.domain.models import EditalDomain, RawEdital

logger = logging.getLogger(__name__)

# Prefixo que o próprio normalizer usa quando não há descrição extraída.
FALLBACK_DESCRIPTION_PREFIX = "Edital de fomento"

# Tipos de documento que só fazem sentido acompanhando um edital.
SUPPORTING_DOCUMENT_TYPES = ("anexo", "alteração", "alteracao")

# Valores canônicos de `status`. O campo serve para filtrar oportunidade vigente
# de encerrada, então não admite variação de grafia.
STATUS_OPEN = "aberto"
STATUS_CLOSED = "encerrado"
CLOSED_SYNONYMS = ("encerrado", "encerrada", "fechado", "fechada", "finalizado")

# Vocabulário canônico de `categoria`. O campo é filtro no portal, e havia nove
# valores distintos em `data/output/` — incluindo `chamadas` (vazamento do slug
# da URL da FAPES), combinações livres devolvidas pelo Mistral como
# `pesquisa e inovação`, e `internacional`, que é âmbito e não tema.
#
# A ordem importa: ao procurar um termo dentro de texto livre, vale o que
# aparecer primeiro, que é como o Mistral escreve o tema principal.
CANONICAL_CATEGORIES = (
    "divulgação de conhecimento",
    "extensão",
    "inovação",
    "pesquisa",
)
CATEGORY_FALLBACK = "outros"

# Modalidade `fluxo-contínuo` marca a chamada aberta permanentemente. Sem ela,
# `data_encerramento` vazio significava tanto "candidate-se a qualquer momento"
# quanto "não sabemos o prazo", e quem usa o portal não distinguia os dois.
#
# Regra do responsável (spec 010, issue #9): o prazo está no edital ou na página;
# se não estiver, é fluxo contínuo. Por isso, depois de o documento ou a página
# terem sido LIDOS, a falta de prazo é evidência de fluxo contínuo. A falha de
# leitura não é: vira erro com nova tentativa (DocumentReadError no normalizador).
# A declaração explícita no texto vale sempre.
#
# Spec 023: a evidência vale só quando o texto lido é o do documento oficial do edital
# (`RawEdital.official_document`). Uma notícia, uma listagem ou um resumo não traz prazo por
# natureza, e isso não prova nada sobre o edital: o item é recusado, não publicado como fluxo
# contínuo.
MODALITY_CONTINUOUS = "fluxo-contínuo"
CONTINUOUS_FLOW_MARKERS = ("fluxo contínuo", "fluxo continuo", "fluxo-contínuo")
# Origem do fluxo contínuo, guardada em registry/fluxo_continuo.json: só a
# deduzida da falta de prazo é relida de tempos em tempos.
REASON_NO_OFFICIAL_DOCUMENT = "sem documento oficial para confirmar o prazo"
ORIGIN_DECLARED = "declarada"
ORIGIN_NO_DEADLINE = "sem-prazo"

# Âmbito geográfico e chave técnica por fonte monitorada. É conhecimento estático
# e certo: a FAPES é a fundação estadual do Espírito Santo, PRPPG e PROEX são
# unidades do IFES, o Horizon é europeu. Não há inferência aqui — o que a origem
# não permite afirmar fica vazio.
SOURCE_PROFILES = {
    "FAPES": ("estadual-ES", "fapes"),
    "FINEP": ("nacional", "finep"),
    "CAPES": ("nacional", "capes"),
    "CNPQ": ("nacional", "cnpq"),
    "CONIF": ("nacional", "conif"),
    "PRPPG/IFES": ("estadual-ES", "prppg_ifes"),
    "PROEX/IFES": ("estadual-ES", "proex_ifes"),
    "HORIZON EUROPE": ("internacional", "horizon"),
    "MCTI": ("nacional", "mcti"),
}

# Valores canônicos de `publico_alvo` (spec 011, issue #12): o vocabulário que
# separa graduando, pós-graduando, pesquisador e docente, para recomendar editais.
CANONICAL_PUBLICO_ALVO = eligibility_rules.PUBLICOS


@dataclass(frozen=True)
class PublicationVerdict:
    """Resultado da avaliação, com o motivo para registrar em log."""

    publishable: bool
    reason: str = ""


def _is_supporting_document(raw_data: RawEdital) -> bool:
    """
    Anexo ou alteração que chegou como item de topo.

    O FapesSource agrupa os documentos de um edital e aninha os demais em
    `attachments`, mas quando um anexo cai sozinho no grupo ele acaba eleito
    como principal por falta de candidato do tipo `edital` — e vira card.
    """
    return (raw_data.document_type or "").strip().lower() in SUPPORTING_DOCUMENT_TYPES


def _is_empty_shell(edital: EditalDomain) -> bool:
    """
    Registro sem conteúdo real: só título, com o resto preenchido por fallback.

    A assinatura é a combinação — descrição gerada a partir do título, nenhum
    cronograma e nenhum prazo. Qualquer uma isolada é aceitável: chamada de
    fluxo contínuo não tem prazo, e há editais legítimos sem cronograma.
    """
    has_generated_description = (edital.descrição or "").startswith(
        FALLBACK_DESCRIPTION_PREFIX
    )
    return (
        has_generated_description
        and not edital.cronograma
        and not (edital.data_encerramento or "").strip()
    )


def _deadline_has_passed(edital: EditalDomain, today: date) -> bool:
    """
    Prazo de encerramento anterior a hoje.

    Prazo ausente não conta como encerrado: pode ser chamada de fluxo contínuo.
    """
    deadline = (edital.data_encerramento or "").strip()
    if not deadline:
        return False
    try:
        return date.fromisoformat(deadline) < today
    except ValueError:
        # Data em formato inesperado não é motivo para descartar o edital.
        return False


def evaluate(
    edital: EditalDomain,
    raw_data: RawEdital,
    today: Optional[date] = None,
) -> PublicationVerdict:
    """Decide se o edital deve ser publicado, e por quê não quando for o caso."""
    reference_day = today or date.today()

    if _is_supporting_document(raw_data):
        return PublicationVerdict(
            False,
            f"documento de apoio ({raw_data.document_type}), não é um edital",
        )
    if _is_empty_shell(edital):
        return PublicationVerdict(
            False, "extração não produziu descrição, cronograma nem prazo"
        )
    if _deadline_has_passed(edital, reference_day):
        return PublicationVerdict(
            False, f"prazo encerrado em {edital.data_encerramento}"
        )
    return PublicationVerdict(True)


def _first_canonical_term(text: str) -> str:
    """Primeiro termo canônico que aparece no texto, por posição."""
    lowered = (text or "").lower()
    positions = [
        (lowered.find(category), category)
        for category in CANONICAL_CATEGORIES
        if lowered.find(category) >= 0
    ]
    if not positions:
        return ""
    return min(positions)[1]


def canonical_category(value: Optional[str], hint_text: str = "") -> str:
    """
    Reduz `categoria` ao vocabulário canônico.

    Três tentativas, em ordem: o valor já é canônico; o valor contém um termo
    canônico (`pesquisa e inovação` → `pesquisa`); ou o tema aparece no texto do
    edital (`hint_text`, com título, descrição e tags). Só então cai em
    `outros` — assim valores que descrevem o instrumento em vez do tema, como
    `chamadas` ou `internacional`, ainda podem ser recuperados pelo conteúdo.
    """
    normalized = (value or "").strip().lower()
    if normalized in CANONICAL_CATEGORIES:
        return normalized
    from_value = _first_canonical_term(normalized)
    if from_value:
        return from_value
    from_hint = _first_canonical_term(hint_text)
    if from_hint:
        return from_hint
    return CATEGORY_FALLBACK


def category_hint_text(edital: EditalDomain) -> str:
    """Texto onde procurar o tema quando `categoria` não é conclusiva."""
    return " ".join(
        [
            edital.nome or "",
            edital.descrição or "",
            " ".join(edital.tags or []),
        ]
    )


def _declared_in_text(edital: EditalDomain) -> bool:
    from src.components.transforms.extraction_prompts import has_continuous_flow_marker

    return has_continuous_flow_marker(f"{edital.nome or ''} {edital.descrição or ''}")


def _has_closing_date(edital: EditalDomain) -> bool:
    return bool((edital.data_encerramento or "").strip())


def resolve_modalidade_and_origin(
    edital: EditalDomain, raw_data: RawEdital, document_read: bool = False
) -> tuple:
    """
    (modalidade, origem do fluxo contínuo), nesta ordem de evidência:

    1. a origem declarou a modalidade (`raw_modalidade`);
    2. a IA disse, ou o texto lido diz, "fluxo contínuo" (`edital.modalidade`);
    3. o nome ou a descrição dizem "fluxo contínuo";
    4. o documento ou a página foram lidos, o texto é o do documento oficial
       (`official_document`) e não há prazo de encerramento.

    A FINEP declara `raw_modalidade` por dedução quando a chamada não tem prazo
    nem anexos para ler; essa origem conta como "sem prazo" e é relida.
    """
    declared = (raw_data.raw_modalidade or "").strip().lower()
    if declared:
        origin = ""
        if declared == MODALITY_CONTINUOUS:
            deduced = "FINEP" in (raw_data.raw_agency or "").upper() and not _has_closing_date(edital)
            origin = ORIGIN_NO_DEADLINE if deduced else ORIGIN_DECLARED
        return declared, origin
    # A declaração lida no documento (IA ou marcador no texto) só vale sem prazo:
    # um edital com data de encerramento não é fluxo contínuo, mesmo que alguma
    # cláusula fale em "fluxo contínuo". Nome e descrição continuam como antes.
    from_document = (edital.modalidade or "").strip().lower() == MODALITY_CONTINUOUS
    if (from_document and not _has_closing_date(edital)) or _declared_in_text(edital):
        return MODALITY_CONTINUOUS, ORIGIN_DECLARED
    if document_read and getattr(raw_data, "official_document", True) and not _has_closing_date(edital):
        return MODALITY_CONTINUOUS, ORIGIN_NO_DEADLINE
    return ("" if from_document else (edital.modalidade or "").strip().lower()), ""


def requires_official_document(edital: EditalDomain, raw_data: RawEdital, document_read: bool = False) -> bool:
    """
    Verdadeiro quando a falta de prazo veio de um texto não oficial (spec 023): o documento foi
    lido, o texto não é o do edital oficial, não há prazo e nada declara fluxo contínuo. O item é
    recusado em vez de publicado como fluxo contínuo.
    """
    if not document_read or getattr(raw_data, "official_document", True) or _has_closing_date(edital):
        return False
    return resolve_modalidade_and_origin(edital, raw_data, document_read=False)[0] != MODALITY_CONTINUOUS


def resolve_modalidade(edital: EditalDomain, raw_data: RawEdital, document_read: bool = False) -> str:
    """Modalidade da chamada; ver `resolve_modalidade_and_origin`."""
    return resolve_modalidade_and_origin(edital, raw_data, document_read)[0]


def _profile_of(edital: EditalDomain) -> tuple:
    return SOURCE_PROFILES.get((edital.orgão_fomento or "").strip().upper(), ("", ""))


def resolve_ambito_geografico(edital: EditalDomain, raw_data: RawEdital) -> str:
    """
    Âmbito geográfico: o declarado pela origem, ou o perfil da fonte.

    A origem tem precedência porque pode ser mais específica — a FINEP informa a
    região da chamada, que não é sempre "Todo Brasil".
    """
    declarado = (raw_data.raw_ambito_geografico or "").strip()
    if declarado:
        return declarado
    if (edital.ambito_geografico or "").strip():
        return edital.ambito_geografico.strip()
    return _profile_of(edital)[0]


def resolve_fonte_key(edital: EditalDomain, raw_data: RawEdital) -> str:
    """Chave técnica da fonte. `orgão_fomento` é rótulo de exibição."""
    declared = (getattr(raw_data, "raw_fonte_key", "") or "").strip()
    if declared:
        return declared
    return _profile_of(edital)[1] or (edital.fonte_key or "").strip()


def resolve_publico_alvo(edital: EditalDomain, raw_data: RawEdital) -> list:
    """
    Público-alvo no vocabulário novo (spec 011).

    O que a fonte declara vale primeiro, convertido do vocabulário antigo. Sem
    declaração da fonte, vale o que a IA leu no documento (é evidência do próprio
    edital, não suposição). Sem nenhum dos dois, lista vazia.
    """
    if raw_data.raw_publico_alvo:
        return eligibility_rules.convert_legacy_publico(raw_data.raw_publico_alvo)
    return eligibility_rules.convert_legacy_publico(edital.publico_alvo or [])


def resolve_status(edital: EditalDomain, today: Optional[date] = None) -> str:
    """
    Status coerente com o prazo, em dois valores canônicos.

    Usado tanto na normalização quanto na manutenção dos arquivos já gravados:
    um edital coletado como `aberto` não se corrige sozinho quando o prazo passa.

    O campo existe para filtrar aberto de encerrado, então só assume
    `STATUS_OPEN` ou `STATUS_CLOSED`. As fontes traziam grafias diferentes para o
    mesmo estado — `aberta` vinha de `situacao` na API da FINEP —, o que tornava o
    campo inútil como filtro.
    """
    reference_day = today or date.today()
    # A fonte tem a palavra final sobre encerramento: a PRPPG/IFES, por exemplo,
    # marca editais como encerrados antes do fim do período declarado. O prazo
    # sozinho não captura encerramento antecipado.
    if (edital.status or "").strip().lower() in CLOSED_SYNONYMS:
        return STATUS_CLOSED
    if _deadline_has_passed(edital, reference_day):
        return STATUS_CLOSED
    return STATUS_OPEN
