"""
Retrato do acervo para a checagem da spec 017.

Lê uma vez por execução os JSONs publicados (`data/output/`) e arquivados
(`data/arquivo/`) e guarda a assinatura de cada edital. Arquivo ilegível fica de
fora, com aviso: a checagem segue com o resto.

Só lê; quem grava é o sink.
"""

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from src.components.transforms.edital_identity import (
    COMMUNITY_SOURCE_KEYS,
    AmendmentTarget,
    EditalSignature,
    same_edital,
    signature,
)

logger = logging.getLogger(__name__)

DEFAULT_OUTPUT_DIR = "data/output"
DEFAULT_ARCHIVE_DIR = "data/arquivo"


@dataclass(frozen=True)
class PublishedEdital:
    caminho: str
    fonte_key: str
    link: str
    nome: str
    assinatura: EditalSignature
    arquivado: bool = False

    @property
    def own_source(self) -> bool:
        return self.fonte_key not in COMMUNITY_SOURCE_KEYS


def _read_dir(directory: str, archived: bool) -> List[PublishedEdital]:
    found: List[PublishedEdital] = []
    base = Path(directory)
    if not base.is_dir():
        return found
    for path in sorted(base.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            logger.warning("Acervo: arquivo ilegível ignorado na checagem: %s (%s)", path.name, exc)
            continue
        if not isinstance(data, dict):
            logger.warning("Acervo: arquivo ilegível ignorado na checagem: %s", path.name)
            continue
        nome = str(data.get("nome") or "")
        found.append(
            PublishedEdital(
                caminho=str(path),
                fonte_key=str(data.get("fonte_key") or ""),
                link=str(data.get("link") or "").strip(),
                nome=nome,
                assinatura=signature(nome, str(data.get("orgão_fomento") or ""), str(data.get("data_encerramento") or "")),
                arquivado=archived,
            )
        )
    return found


def load(output_dir: str = DEFAULT_OUTPUT_DIR, archive_dir: str = DEFAULT_ARCHIVE_DIR) -> List[PublishedEdital]:
    """Todos os editais publicados e arquivados, com a assinatura."""
    return _read_dir(output_dir, False) + _read_dir(archive_dir, True)


def _prefer_own_source(matches: List[PublishedEdital]) -> Optional[PublishedEdital]:
    if not matches:
        return None
    own = [item for item in matches if item.own_source]
    return (own or matches)[0]


def find(index: List[PublishedEdital], sig: EditalSignature, exclude_link: str = "") -> Optional[PublishedEdital]:
    """O edital do acervo igual a `sig` (o de fonte própria, se houver mais de um)."""
    exclude = (exclude_link or "").strip()
    return _prefer_own_source(
        [item for item in index if item.link != exclude and same_edital(sig, item.assinatura)]
    )


def find_target(index: List[PublishedEdital], target: AmendmentTarget) -> Optional[PublishedEdital]:
    """
    O edital que a alteração cita. Com órgão conhecido, ele precisa bater; sem
    órgão, só vale um único edital com aquele número/ano no acervo.
    """
    same_number = [
        item for item in index
        if (item.assinatura.numero, item.assinatura.ano) == (target.numero, target.ano)
    ]
    if target.orgaos:
        return _prefer_own_source([item for item in same_number if item.assinatura.orgaos & target.orgaos])
    return same_number[0] if len(same_number) == 1 else None


def by_link(index: List[PublishedEdital], link: str) -> Optional[PublishedEdital]:
    link = (link or "").strip()
    return next((item for item in index if item.link == link), None)
