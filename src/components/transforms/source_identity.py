"""
"O mesmo edital" dentro de uma fonte própria (spec 019).

Três defeitos reais (acervo de 16/12/2026) deixavam o mesmo edital em dois
arquivos, ou um tópico cancelado como aberto:

- FAPES: o link do PDF tem `?v=<número>`, que muda sozinho; o mesmo documento
  virava link novo. A identidade ignora os parâmetros de cache.
- Horizon: o código do tópico ganhou um segmento de ano
  (`HORIZON-EIC-PATHFINDERCHALLENGES-01-01` → `HORIZON-EIC-2026-…`). A
  identidade é o código sem os anos, o título e o prazo: edições diferentes
  (2026 × 2027) têm prazos diferentes e continuam separadas; calls diferentes
  (`-SPACE-03-83` × `-SPACE-07-83`) têm códigos diferentes.
  Tópico com código `-CANCELLED` nunca fica aberto.
- FINEP: a mesma chamada aparece com dois ids da API (uma página com o edital,
  outra sem documento). A identidade é título, data de publicação e descrição.

`plan_cleanup` decide o que fazer com os arquivos já gravados; quem apaga e
grava é o sink. Regras puras.
"""

import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

CACHE_PARAMS = ("v",)
CANCELLED_SUFFIX = "-CANCELLED"
YEAR_SEGMENT = re.compile(r"-(?:19|20)\d{2}(?=-|$)")
SUFFIX_PATTERN = re.compile(r"_[0-9a-f]{6}$")
PUBLICATION_EVENT_TOKENS = ("publicação", "publicacao")
EDITAL_ATTACHMENT_TOKENS = ("edital", "regulamento", "chamada")
# Começo da descrição que entra na identidade da FINEP: a página com o edital
# acrescenta "Envie sua proposta aqui" no fim (721681 × 721708, 16/12/2026).
FINEP_DESCRIPTION_CHARS = 300

RULE_FAPES = "fapes-cache"
RULE_HORIZON_RENAMED = "horizon-renomeado"
RULE_HORIZON_CANCELLED = "horizon-cancelado"
RULE_FINEP = "finep-irma-sem-documento"
RULES_BY_SOURCE = {"fapes": RULE_FAPES, "horizon": RULE_HORIZON_RENAMED, "finep": RULE_FINEP}

ACTION_MERGE = "manter-e-remover"
ACTION_CLOSE = "encerrar"


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def link_identity(url: str) -> str:
    """O link sem os parâmetros de cache (`?v=…`); os outros parâmetros ficam, na ordem."""
    parsed = urlparse((url or "").strip())
    if not parsed.query:
        return (url or "").strip()
    kept = [(key, value) for key, value in parse_qsl(parsed.query, keep_blank_values=True) if key not in CACHE_PARAMS]
    return urlunparse(parsed._replace(query=urlencode(kept)))


def horizon_code(link: str) -> str:
    return (link or "").rstrip("/").rsplit("/", 1)[-1]


def is_cancelled_code(code: str) -> bool:
    return (code or "").upper().endswith(CANCELLED_SUFFIX)


def _publication_date(edital: Dict) -> str:
    for event in edital.get("cronograma") or []:
        if isinstance(event, dict) and any(t in (event.get("evento") or "").lower() for t in PUBLICATION_EVENT_TOKENS):
            return event.get("data") or ""
    return edital.get("data_abertura") or ""


def identity(fonte_key: str, edital: Dict) -> Optional[Tuple]:
    """Quem é o mesmo edital nesta fonte; None para as fontes sem regra."""
    if fonte_key == "fapes":
        return ("fapes", link_identity(edital.get("link") or ""))
    if fonte_key == "horizon":
        code = YEAR_SEGMENT.sub("", horizon_code(edital.get("link") or ""))
        return ("horizon", code, _plain(edital.get("nome") or ""), edital.get("data_encerramento") or "")
    if fonte_key == "finep":
        description = _plain(edital.get("descrição") or "")[:FINEP_DESCRIPTION_CHARS]
        return ("finep", _plain(edital.get("nome") or ""), _publication_date(edital), description)
    return None


@dataclass
class SavedFile:
    caminho: str
    dados: Dict
    arquivado: bool = False

    @property
    def basename(self) -> str:
        return Path(self.caminho).stem

    @property
    def has_suffix(self) -> bool:
        return bool(SUFFIX_PATTERN.search(self.basename))

    @property
    def clean_basename(self) -> str:
        return SUFFIX_PATTERN.sub("", self.basename)


@dataclass
class Correction:
    regra: str
    acao: str
    mantido: Optional[SavedFile] = None
    removidos: List[SavedFile] = field(default_factory=list)
    regravar_em: Optional[str] = None  # caminho sem sufixo para o mantido
    caminho: str = ""  # ação "encerrar"


def _has_edital_attachment(saved: SavedFile) -> bool:
    return any(
        any(token in _plain(anexo.get("titulo") or "") for token in EDITAL_ATTACHMENT_TOKENS)
        for anexo in saved.dados.get("anexos") or [] if isinstance(anexo, dict)
    )


def choose_keeper(group: List[SavedFile], fonte_key: str) -> SavedFile:
    """O arquivo que fica (research R4): o mais completo, na ordem dos critérios."""
    def score(saved: SavedFile):
        has_year = bool(YEAR_SEGMENT.search(horizon_code(saved.dados.get("link") or ""))) if fonte_key == "horizon" else False
        return (
            _has_edital_attachment(saved) if fonte_key == "finep" else False,
            has_year,
            len(saved.dados.get("anexos") or []),
            len(saved.dados.get("cronograma") or []),
            not saved.arquivado,
            not saved.has_suffix,
        )
    return max(group, key=score)


def plan_cleanup(saved: List[SavedFile], fonte_key: str) -> List[Correction]:
    """As correções para os arquivos já gravados de uma fonte (sem tocar em disco)."""
    corrections: List[Correction] = []
    rule = RULES_BY_SOURCE.get(fonte_key)
    if rule is None:
        return corrections
    groups: Dict[Tuple, List[SavedFile]] = {}
    for item in saved:
        key = identity(fonte_key, item.dados)
        if key is not None:
            groups.setdefault(key, []).append(item)
    removed = set()
    for group in groups.values():
        if len(group) < 2:
            continue
        keeper = choose_keeper(group, fonte_key)
        others = [item for item in group if item is not keeper]
        removed.update(item.caminho for item in others)
        target = None
        if keeper.has_suffix:
            # O mesmo edital cai sempre no mesmo arquivo: o nome sem sufixo, na pasta do mantido.
            clean = str(Path(keeper.caminho).with_name(keeper.clean_basename + ".json"))
            if any(item.caminho == clean for item in others) or not Path(clean).exists():
                target = clean
        corrections.append(Correction(rule, ACTION_MERGE, mantido=keeper, removidos=others, regravar_em=target))
    if fonte_key == "horizon":
        for item in saved:
            if item.caminho in removed:
                continue
            if is_cancelled_code(horizon_code(item.dados.get("link") or "")) and item.dados.get("status") != "encerrado":
                corrections.append(Correction(RULE_HORIZON_CANCELLED, ACTION_CLOSE, caminho=item.caminho))
    return corrections
