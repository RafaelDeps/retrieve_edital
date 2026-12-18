"""
Identidade de um edital para a checagem contra o acervo (spec 017).

O mesmo edital chega pela comunidade com outro link (a página da universidade
que divulga a chamada do CNPq, o endereço com e sem `www`). Comparar só o link
deixava passar o card repetido. Aqui o edital vira uma assinatura com quatro
sinais normalizados (órgão, número/ano, prazo e título) e a regra
`same_edital` decide, sem IA:

1. os órgãos precisam se cruzar (sigla e nome por extenso contam igual);
2. com número/ano nos dois lados, número e ano iguais decidem: é o mesmo, com o
   prazo igual, ausente ou diferente (o prazo diferente costuma ser prorrogação).
   Exceção: os dois títulos têm palavras próprias e nenhuma em comum (a CAPES
   publicou o PARFOR e o PDAI como "Edital nº 23/2026");
3. sem número/ano em algum lado, título normalizado igual e prazo igual (ou os
   dois sem prazo, fluxo contínuo);
4. o resto é edital diferente.

`amendment_target` reconhece a alteração (retificação, errata, prorrogação,
aditivo, suplemento) que cita outro edital, e devolve o número/ano citado.

Só regras puras: nada aqui lê ou grava arquivo.
"""

import re
import unicodedata
from dataclasses import dataclass
from typing import FrozenSet, Optional, Tuple

from src.components.sources.document_selection import AMENDMENT_TOKENS

# Sigla canônica -> formas por extenso (já normalizadas: sem acento, minúsculas).
AGENCY_ALIASES = {
    "cnpq": ("conselho nacional de desenvolvimento cientifico e tecnologico",),
    "capes": ("coordenacao de aperfeicoamento de pessoal de nivel superior",),
    "finep": ("financiadora de estudos e projetos", "financiadora de inovacao e pesquisa"),
    "fapes": ("fundacao de amparo a pesquisa e inovacao do espirito santo",
              "fundacao de amparo a pesquisa do espirito santo"),
    "conif": ("conselho nacional das instituicoes da rede federal",),
    "ifes": ("instituto federal do espirito santo",),
    "horizon europe": ("comissao europeia", "european commission", "horizonte europa"),
    "mcti": ("ministerio da ciencia tecnologia e inovacao",),
    "fapesc": ("fundacao de amparo a pesquisa e inovacao do estado de santa catarina",),
    "fapemig": ("fundacao de amparo a pesquisa do estado de minas gerais",),
    "fapesp": ("fundacao de amparo a pesquisa do estado de sao paulo",),
}
# Siglas de órgão que, citadas no nome, também contam como órgão do edital
# ("CHAMADA CNPQ/CAPES Nº 30/2026" é do CNPq e da CAPES).
NAME_AGENCY_TOKENS = ("cnpq", "capes", "finep", "fapes", "conif", "mcti", "fapesc", "fapemig", "fapesp")
# Órgão composto das fontes próprias: "PRPPG/IFES" é o IFES.
AGENCY_PARTS_SEPARATORS = re.compile(r"[/|,;()]| - | – ")

EDITAL_WORDS = r"(?:edital|chamada(?:\s+publica)?|selecao\s+publica)"
_NUMBER = r"n?\s*[.o°º]*\s*(\d{1,4})"
# "Edital nº 22/2026", "Chamada CNPq nº 038/2026", "Edital FAPES 28-2026",
# "Edital CONIF/DIRINTER nº 11, de 3 de dezembro de 2026".
NUMBER_YEAR_PATTERNS = (
    re.compile(EDITAL_WORDS + r"[^0-9]{0,40}?" + _NUMBER + r"\s*[/-]\s*(\d{4})\b"),
    re.compile(EDITAL_WORDS + r"[^0-9]{0,40}?" + _NUMBER + r"\s*,\s*de\s+\d{1,2}\s+de\s+[a-z]+\s+de\s+(\d{4})\b"),
)
# Edital citado por uma alteração: "do Edital nº 3/2026", "ao Edital PRPPG 13/2026".
CITED_EDITAL_PATTERN = re.compile(
    r"\b(?:do|ao|no|da|referente\s+ao)\s+" + EDITAL_WORDS + r"[^0-9]{0,40}?" + _NUMBER + r"\s*[/-]\s*(\d{4})\b"
)
EXTRA_AMENDMENT_TOKENS = ("prorrogacao", "adendo", "suplemento", "suplementar")
AMENDMENT_MARKERS = tuple(AMENDMENT_TOKENS) + EXTRA_AMENDMENT_TOKENS
# Só o começo do documento: é onde a alteração diz qual edital altera.
AMENDMENT_TEXT_HEAD = 2000

TITLE_STOPWORDS = frozenset(
    "a o as os de da do das dos e em no na nos nas para por com ao aos um uma n no".split()
)

# Palavras de título que não distinguem um edital de outro.
GENERIC_TITLE_WORDS = frozenset(
    "programa programas projeto projetos apoio bolsa bolsas pesquisa selecao processo seletivo "
    "concurso premio fomento inscricao inscricoes credenciamento rodada".split()
)

COMMUNITY_SOURCE_KEYS = ("comunidade", "fontes_comunidade")
COMMUNITY_LABEL = "indicação da comunidade"
SOURCE_LABELS = {
    "cnpq": "CNPq",
    "capes": "CAPES",
    "finep": "FINEP",
    "fapes": "FAPES",
    "conif": "CONIF",
    "prppg_ifes": "PRPPG/IFES",
    "proex_ifes": "PROEX/IFES",
    "horizon": "Horizon Europe",
    "mcti": "MCTI",
}


def normalize(text: str) -> str:
    """Sem acento, minúsculas, pontuação vira espaço (menos / e -), espaços simples."""
    decomposed = unicodedata.normalize("NFKD", text or "")
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    plain = plain.replace("–", "-").replace("—", "-")
    plain = re.sub(r"[^\w/\-°º.,]+", " ", plain)
    return " ".join(plain.split())


def _words(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", normalize(text)).split())


def _canonical_agency(part: str) -> str:
    words = _words(part)
    if not words:
        return ""
    for sigla, names in AGENCY_ALIASES.items():
        if words == _words(sigla) or words in names:
            return sigla
        if any(name in words for name in names):
            return sigla
    return words


def agency_keys(orgao: str, nome: str = "") -> FrozenSet[str]:
    """Órgãos do edital: o do campo (e suas partes) mais as siglas citadas no nome."""
    keys = set()
    orgao_norm = normalize(orgao)
    whole = _canonical_agency(orgao_norm)
    if whole:
        keys.add(whole)
    for part in AGENCY_PARTS_SEPARATORS.split(orgao_norm):
        canonical = _canonical_agency(part)
        if canonical:
            keys.add(canonical)
    name_words = set(_words(nome).split())
    keys.update(token for token in NAME_AGENCY_TOKENS if token in name_words)
    return frozenset(keys)


def number_year(nome: str) -> Tuple[Optional[int], Optional[int]]:
    """(número, ano) do edital no nome; (None, None) sem número."""
    text = normalize(nome)
    for pattern in NUMBER_YEAR_PATTERNS:
        match = pattern.search(text)
        if match:
            return int(match.group(1)), int(match.group(2))
    return None, None


def title_key(nome: str) -> str:
    """Título sem "edital/chamada", número, ano, órgãos e palavras vazias."""
    words = _words(nome)
    words = re.sub(r"\b(?:edital|chamada|publica|selecao)\b", " ", words)
    words = re.sub(r"\b\d+\b", " ", words)
    kept = [w for w in words.split() if w not in TITLE_STOPWORDS and w not in NAME_AGENCY_TOKENS]
    return " ".join(kept)


@dataclass(frozen=True)
class EditalSignature:
    orgaos: FrozenSet[str]
    numero: Optional[int]
    ano: Optional[int]
    prazo: str
    titulo: str

    @property
    def has_number(self) -> bool:
        return self.numero is not None and self.ano is not None


def signature(nome: str, orgao: str, prazo: str) -> EditalSignature:
    numero, ano = number_year(nome)
    return EditalSignature(
        orgaos=agency_keys(orgao, nome),
        numero=numero,
        ano=ano,
        prazo=(prazo or "").strip(),
        titulo=title_key(nome),
    )


def same_edital(a: EditalSignature, b: EditalSignature) -> bool:
    """A regra de `research.md` R2 (spec 017)."""
    if not (a.orgaos & b.orgaos):
        return False
    if a.has_number and b.has_number:
        return (a.numero, a.ano) == (b.numero, b.ano) and not _titles_disjoint(a.titulo, b.titulo)
    if not a.titulo or a.titulo != b.titulo:
        return False
    return a.prazo == b.prazo


def _titles_disjoint(a: str, b: str) -> bool:
    """Os dois títulos têm palavras próprias e nenhuma em comum."""
    words_a = set(a.split()) - GENERIC_TITLE_WORDS
    words_b = set(b.split()) - GENERIC_TITLE_WORDS
    return bool(words_a) and bool(words_b) and not (words_a & words_b)


@dataclass(frozen=True)
class AmendmentTarget:
    numero: int
    ano: int
    orgaos: FrozenSet[str] = frozenset()


def _has_amendment_marker(text: str) -> bool:
    words = set(_words(text).split())
    return any(token in words for token in AMENDMENT_MARKERS)


def amendment_target(titulo: str, link: str = "", nome: str = "", texto_inicio: str = "", orgao: str = "") -> Optional[AmendmentTarget]:
    """
    O edital que este documento altera, ou None quando não é alteração.

    É alteração quando o título, o nome do arquivo, o nome extraído ou o começo do
    texto têm um marcador (retificação, errata, prorrogação, aditivo, adendo,
    suplemento) **e** citam outro edital ("do Edital nº 3/2026"). Um "Edital
    Suplementar nº 66/2025" tem número próprio e não cita outro: é edital.
    """
    filename = (link or "").split("?")[0].rstrip("/").rsplit("/", 1)[-1]
    head = (texto_inicio or "")[:AMENDMENT_TEXT_HEAD]
    labels = " ".join(part for part in (titulo, filename.replace("-", " ").replace("_", " "), nome) if part)
    if not (_has_amendment_marker(labels) or _has_amendment_marker(head[:300])):
        return None
    for text in (titulo, nome, filename.replace("-", " ").replace("_", " "), head):
        match = CITED_EDITAL_PATTERN.search(normalize(text))
        if match:
            return AmendmentTarget(int(match.group(1)), int(match.group(2)), agency_keys(orgao, f"{titulo} {nome}"))
        # "Retificação nº 1 - Edital 3/2026", "Prorrogação de prazo – Edital 09/2026":
        # o edital vem depois do marcador, sem preposição.
        plain = normalize(text)
        marker_at = min(
            (plain.find(token) for token in AMENDMENT_MARKERS if token in plain), default=-1
        )
        if marker_at >= 0:
            rest = plain[marker_at:]
            for pattern in NUMBER_YEAR_PATTERNS:
                found = pattern.search(rest)
                if found and not _edital_number_right_after_marker(plain, marker_at, found):
                    return AmendmentTarget(int(found.group(1)), int(found.group(2)), agency_keys(orgao, f"{titulo} {nome}"))
    return None


def _edital_number_right_after_marker(plain: str, marker_at: int, found) -> bool:
    """
    "edital suplementar fapesc n.o 66/2025": o número pertence ao próprio edital
    quando "edital" vem antes do marcador (o documento é um edital, não cita outro).
    """
    before = plain[max(0, marker_at - 12):marker_at]
    return bool(re.search(EDITAL_WORDS + r"\s*$", before))


def fonte_label(fonte_key: str) -> str:
    """Nome da fonte para o log e as respostas ("cnpq" -> "CNPq")."""
    key = (fonte_key or "").strip().lower()
    if key in COMMUNITY_SOURCE_KEYS or not key:
        return COMMUNITY_LABEL
    return SOURCE_LABELS.get(key, key.upper())
