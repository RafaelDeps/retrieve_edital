"""
O que a comunidade acrescentou ao acervo (spec 017): `registry/complementos_comunidade.json`.

Seções:

- `complementos`: para cada edital de **fonte própria**, o que a comunidade juntou
  (anexos de alteração, campos mudados pela alteração, campos vazios completados).
  A fonte própria regrava o JSON quando relê o edital; o complemento é reaplicado
  depois disso, até a própria fonte trazer o mesmo dado.
- `pendentes`: alterações já lidas cujo edital original ainda não está no portal;
  entram nele, sem nova leitura, quando ele chegar (até 1 ano).
- `duplicatas`: links da comunidade que são o mesmo edital de outro já publicado;
  não são lidos de novo enquanto o original existir.
- `respostas`: respostas de indicações a enviar (só o fluxo de indicações tem o
  cliente das issues).

Funções de módulo, como `rejection_store`.
"""

import json
import logging
import os
from datetime import date, timedelta
from typing import Dict, Iterable, List, Optional, Set

logger = logging.getLogger(__name__)

FILENAME = "complementos_comunidade.json"
DEFAULT_PATH = f"registry/{FILENAME}"
PENDING_TTL_ENV = "COMPLEMENTOS_PENDENTES_TTL_DIAS"
DEFAULT_PENDING_TTL_DAYS = 365
SECTIONS = ("complementos", "pendentes", "duplicatas", "respostas")


class ComplementsStoreError(Exception):
    """O índice existe mas não pode ser lido: a checagem não deve apagar o que há nele."""


def empty() -> Dict:
    return {"complementos": {}, "pendentes": {}, "duplicatas": {}, "respostas": []}


def load(path: str = DEFAULT_PATH) -> Dict:
    if not os.path.exists(path):
        return empty()
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except (OSError, ValueError) as exc:
        raise ComplementsStoreError(f"índice de complementos ilegível ({exc})") from exc
    if not isinstance(data, dict):
        raise ComplementsStoreError("índice de complementos ilegível (não é um objeto)")
    base = empty()
    for key in SECTIONS:
        if isinstance(data.get(key), type(base[key])):
            base[key] = data[key]
    return base


def path_next_to(processed_index_path: str) -> str:
    """O índice fica na mesma pasta do índice de processados (testes usam tmp)."""
    return os.path.join(os.path.dirname(processed_index_path) or ".", FILENAME)


def save(data: Dict, path: str = DEFAULT_PATH) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2, sort_keys=True)


def pending_ttl_days() -> int:
    raw = os.getenv(PENDING_TTL_ENV)
    try:
        value = int(raw) if raw and raw.strip() else DEFAULT_PENDING_TTL_DAYS
    except ValueError:
        value = -1
    if value <= 0:
        logger.warning("%s inválido (%r); usando o padrão %s.", PENDING_TTL_ENV, raw, DEFAULT_PENDING_TTL_DAYS)
        return DEFAULT_PENDING_TTL_DAYS
    return value


# ---- duplicatas ---------------------------------------------------------------------


def record_duplicate(data: Dict, link: str, link_original: str, fonte: str, today: date) -> None:
    data["duplicatas"][link] = {"link_original": link_original, "fonte": fonte, "desde": today.isoformat()}


def active_duplicates(data: Dict, published_links: Set[str]) -> Set[str]:
    """
    Links de duplicata cujo original ainda está no acervo. As outras saem do
    índice: sem o original, o link pode ser lido de novo (FR-010).
    """
    active, gone = set(), []
    for link, entry in data["duplicatas"].items():
        if (entry or {}).get("link_original") in published_links:
            active.add(link)
        else:
            gone.append(link)
    for link in gone:
        logger.info("Duplicata liberada (o original saiu do acervo): %s", link)
        del data["duplicatas"][link]
    return active


# ---- pendentes ------------------------------------------------------------------------


def add_pending(data: Dict, link: str, entry: Dict, today: date) -> None:
    data["pendentes"][link] = {**entry, "desde": today.isoformat()}


def pending_links(data: Dict) -> Set[str]:
    return set(data["pendentes"])


def expired_pending(data: Dict, today: date, ttl_days: Optional[int] = None) -> List[str]:
    ttl = ttl_days or pending_ttl_days()
    expired = []
    for link, entry in data["pendentes"].items():
        try:
            since = date.fromisoformat((entry or {}).get("desde") or "")
        except ValueError:
            since = today
        if today - since > timedelta(days=ttl):
            expired.append(link)
    return expired


# ---- complementos ----------------------------------------------------------------------


def complement_for(data: Dict, link: str) -> Optional[Dict]:
    return data["complementos"].get(link)


def upsert_complement(
    data: Dict,
    link: str,
    fonte_key: str,
    today: date,
    origem: str,
    anexos: Iterable[Dict] = (),
    alterados: Optional[Dict] = None,
    completados: Optional[Dict] = None,
) -> Dict:
    entry = data["complementos"].setdefault(
        link, {"fonte_key": fonte_key, "anexos": [], "alterados": {}, "completados": {}, "origens": []}
    )
    known = {item.get("link") for item in entry["anexos"]}
    for anexo in anexos:
        if anexo.get("link") and anexo["link"] not in known:
            entry["anexos"].append(dict(anexo))
            known.add(anexo["link"])
    entry["alterados"].update(alterados or {})
    for field, value in (completados or {}).items():
        entry["completados"].setdefault(field, value)
    if origem and origem not in entry["origens"]:
        entry["origens"].append(origem)
    entry["atualizado_em"] = today.isoformat()
    return entry


def is_empty_complement(entry: Dict) -> bool:
    return not (entry.get("anexos") or entry.get("alterados") or entry.get("completados"))


# ---- respostas -------------------------------------------------------------------------


def queue_reply(data: Dict, issue: int, text: str) -> None:
    data["respostas"].append({"issue": issue, "texto": text})


def take_replies(data: Dict) -> List[Dict]:
    replies = list(data["respostas"])
    data["respostas"] = []
    return replies
