"""
Como o que a comunidade traz entra num edital já publicado (spec 017).

- `completados` (FR-011): campos vazios do publicado recebem o valor da
  comunidade; valor existente nunca é trocado.
- `alterados` (FR-015): o que a alteração muda de forma explícita (prazo, datas,
  cronograma, valor) sobrescreve, desde que a alteração traga valor.
- `anexos`: o documento da alteração entra sem repetição (mesmo link).

Com o cronograma ou o prazo mudados, status e próxima etapa são recalculados.
`retire` tira do complemento o que a fonte própria já passou a trazer (FR-025).

Regras puras sobre dicionários: quem grava é o sink.
"""

import copy
from datetime import date
from typing import Dict, List, Tuple

from src.components.transforms import schedule_rules
from src.components.transforms.publication_rules import STATUS_CLOSED, STATUS_OPEN

# Campos que uma alteração pode mudar (FR-015).
AMENDABLE_FIELDS = ("data_encerramento", "data_abertura", "cronograma", "valor_estimado")
# Campos que a comunidade pode completar quando vazios no publicado (FR-011).
# A `modalidade` fica de fora (spec 023): é afirmação da origem que leu o edital e
# nenhuma outra fonte a escreve; o complemento antigo que a traga é ignorado ao aplicar.
COMPLETABLE_FIELDS = (
    "data_abertura",
    "data_encerramento",
    "cronograma",
    "anexos",
    "publico_alvo",
    "ambito_geografico",
    "valor_estimado",
    "trl_exigido",
    "elegibilidade",
)
SCHEDULE_FIELDS = ("data_encerramento", "cronograma")


def is_empty(value) -> bool:
    return value is None or value == "" or value == [] or value == {}


def completable_fields(publicado: Dict, comunidade: Dict) -> Dict:
    """Campos vazios do publicado que a comunidade traz preenchidos."""
    return {
        field: copy.deepcopy(comunidade[field])
        for field in COMPLETABLE_FIELDS
        if is_empty(publicado.get(field)) and not is_empty(comunidade.get(field))
    }


def amended_fields(alteracao: Dict) -> Dict:
    """O que a alteração lida muda: só os campos de FR-015 que vieram com valor."""
    return {
        field: copy.deepcopy(alteracao[field])
        for field in AMENDABLE_FIELDS
        if not is_empty(alteracao.get(field))
    }


def _refresh_schedule(data: Dict, today: date) -> None:
    derived = schedule_rules.derive_schedule_fields(data.get("cronograma") or [], today)
    data["chamadas"] = derived["chamadas"]
    data["proxima_etapa"] = derived["proxima_etapa"]
    prazo = (data.get("data_encerramento") or "").strip()
    if prazo:
        try:
            passed = date.fromisoformat(prazo) < today
        except ValueError:
            return
        data["status"] = STATUS_CLOSED if passed else STATUS_OPEN


def _title(value) -> str:
    from src.components.transforms.edital_identity import normalize

    return normalize(str(value or ""))


def merge_complement(publicado: Dict, complemento: Dict, today: date) -> Tuple[Dict, List[str]]:
    """
    O publicado com o complemento aplicado, e os campos que mudaram.
    `complemento`: {"anexos": [...], "alterados": {...}, "completados": {...}}.
    """
    data = copy.deepcopy(publicado)
    changed: List[str] = []

    anexos = list(data.get("anexos") or [])
    known = {item.get("link") for item in anexos if isinstance(item, dict)}
    known_titles = {_title(item.get("titulo")) for item in anexos if isinstance(item, dict)} - {""}
    added = []
    for item in complemento.get("anexos") or []:
        # A mesma retificação por outro link (outra fonte) entra uma vez só.
        if item.get("link") in known or _title(item.get("titulo")) in known_titles:
            continue
        added.append(dict(item))
        known.add(item.get("link"))
        known_titles.add(_title(item.get("titulo")))
    if added:
        data["anexos"] = anexos + added
        changed.append("anexos")

    for field, value in (complemento.get("alterados") or {}).items():
        if field not in AMENDABLE_FIELDS or is_empty(value):
            continue
        if field == "cronograma":
            # A alteração costuma trazer só as etapas que mudam: as dela valem, e as
            # outras etapas do original ficam.
            from src.components.transforms.edital_normalizer import merge_cronograma

            value = merge_cronograma(value, data.get("cronograma") or [])
        if data.get(field) != value:
            data[field] = copy.deepcopy(value)
            changed.append(field)

    for field, value in (complemento.get("completados") or {}).items():
        if field in COMPLETABLE_FIELDS and is_empty(data.get(field)) and not is_empty(value):
            data[field] = copy.deepcopy(value)
            changed.append(field)

    if any(field in SCHEDULE_FIELDS for field in changed):
        _refresh_schedule(data, today)
    return data, changed


def retire(complemento: Dict, publicado_pela_fonte: Dict) -> Tuple[Dict, List[str]]:
    """
    O complemento sem o que a fonte própria já traz: anexo com o mesmo link e
    campo completado que a fonte preencheu. Devolve (complemento, o que saiu).
    """
    entry = copy.deepcopy(complemento)
    removed: List[str] = []
    source_links = {item.get("link") for item in publicado_pela_fonte.get("anexos") or [] if isinstance(item, dict)}
    kept = []
    for anexo in entry.get("anexos") or []:
        if anexo.get("link") in source_links:
            removed.append(f"anexo {anexo.get('titulo') or anexo.get('link')}")
        else:
            kept.append(anexo)
    entry["anexos"] = kept
    if not kept:
        # A alteração veio com o anexo; a fonte trazendo o documento, ela já lê
        # as datas novas dele (spec 010): os campos alterados saem também.
        if entry.get("alterados") and any(r.startswith("anexo") for r in removed):
            removed.extend(f"campo {field}" for field in entry["alterados"])
            entry["alterados"] = {}
    for field in list(entry.get("completados") or {}):
        if not is_empty(publicado_pela_fonte.get(field)):
            del entry["completados"][field]
            removed.append(f"campo {field}")
    return entry, removed
