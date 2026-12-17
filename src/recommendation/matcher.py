"""
Quem recomendar para cada edital (spec 012, revista na spec 020).

1. Filtros: edital aberto com prazo ≥ hoje + 3 dias (ou fluxo contínuo) e
   titulação da pessoa ≥ a exigida (desconhecida passa).
2. Semelhança: cosseno entre o vetor do edital e o do perfil da pessoa.
3. Centragem dupla para docentes: da semelhança bruta tiram-se a média do
   professor (contra todos os editais) e a do edital (contra todos os professores).
4. Limite: semelhança bruta ≥ LIMITE_MINIMO e ajustada ≥ DESVIOS × desvio das
   ajustadas do edital (só quem se destaca).
5. Até RECOMENDACAO_MAX_PROFESSORES (padrão 8) pessoas. Grupos de pesquisa não
   são indicados (spec 020).

As evidências (projetos e artigos relacionados e temas em comum) saem só dos
dados reais do Horizon, sem IA; são a única base do porquê de cada pessoa.
"""

import os
import statistics
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from src.recommendation.embeddings import cosine, text_key
from src.recommendation.horizon_profiles import Professor, ProjectRef, degree_rank

MIN_THRESHOLD_ENV = "RECOMENDACAO_LIMITE_MINIMO"
DEVIATIONS_ENV = "RECOMENDACAO_DESVIOS"
MAX_PROFESSORS_ENV = "RECOMENDACAO_MAX_PROFESSORES"
MIN_DAYS_ENV = "RECOMENDACAO_PRAZO_MINIMO_DIAS"
DEFAULT_MIN_THRESHOLD = 0.6
DEFAULT_DEVIATIONS = 1.5
DEFAULT_MAX_PROFESSORS = 8
DEFAULT_MIN_DAYS = 3

CONTINUOUS_FLOW = "fluxo-contínuo"
HORIZON_SOURCE = "horizon"
EDITAL_DESCRIPTION_CHARS = 2000
MIN_WORD_LENGTH = 4
MAX_RELEVANT_PROJECTS = 2
MAX_RELEVANT_ARTICLES = 2


def _env_number(name: str, default: float, cast=float) -> float:
    raw = os.getenv(name)
    try:
        value = cast(raw) if raw and raw.strip() else default
    except ValueError:
        value = default
    return value if value > 0 else default


def _plain_words(text: str) -> set:
    decomposed = unicodedata.normalize("NFKD", text or "")
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    words = "".join(ch if ch.isalnum() else " " for ch in plain).split()
    return {w for w in words if len(w) >= MIN_WORD_LENGTH}


@dataclass
class Indicacao:
    professor: Professor
    score: float
    projetos_relevantes: List[ProjectRef] = field(default_factory=list)
    temas_em_comum: List[str] = field(default_factory=list)
    artigos_relevantes: List[str] = field(default_factory=list)
    porque: str = ""

    @property
    def has_evidence(self) -> bool:
        return bool(self.projetos_relevantes or self.artigos_relevantes or self.temas_em_comum)


@dataclass
class Recomendacao:
    edital: dict
    indicacoes: List[Indicacao] = field(default_factory=list)
    limite: float = 0.0

    @property
    def best_score(self) -> float:
        return max((i.score for i in self.indicacoes), default=0.0)

    @property
    def is_horizon(self) -> bool:
        return (self.edital.get("fonte_key") or "") == HORIZON_SOURCE


def edital_text(edital: dict) -> str:
    eleg = edital.get("elegibilidade") or {}
    parts = [
        edital.get("nome") or "",
        (edital.get("descrição") or "")[:EDITAL_DESCRIPTION_CHARS],
        "Áreas: " + "; ".join(eleg.get("areas_conhecimento") or []) if eleg.get("areas_conhecimento") else "",
        eleg.get("requisitos_resumo") or "",
        "Temas: " + "; ".join(edital.get("tags") or []) if edital.get("tags") else "",
    ]
    return "\n".join(p for p in parts if p)


def closing_date(edital: dict) -> Optional[date]:
    try:
        return date.fromisoformat((edital.get("data_encerramento") or "").strip())
    except ValueError:
        return None


def eligible_edital(edital: dict, today: date, min_days: Optional[int] = None) -> bool:
    if (edital.get("status") or "") != "aberto":
        return False
    if (edital.get("modalidade") or "") == CONTINUOUS_FLOW:
        return True
    min_days = int(min_days if min_days is not None else _env_number(MIN_DAYS_ENV, DEFAULT_MIN_DAYS, int))
    closing = closing_date(edital)
    return closing is not None and closing >= today + timedelta(days=min_days)


def degree_ok(professor: Professor, titulacao_minima: str) -> bool:
    """Pode ser indicado: sem exigência, titulação desconhecida ou titulação ≥ a mínima."""
    if not titulacao_minima or professor.titulacao is None:
        return True
    return degree_rank(professor.titulacao) >= degree_rank(titulacao_minima)


def threshold(scores: Sequence[float]) -> float:
    """Desvios-padrão acima de zero nas semelhanças já centradas do edital."""
    deviations = _env_number(DEVIATIONS_ENV, DEFAULT_DEVIATIONS)
    if len(scores) < 2:
        return 0.0
    return deviations * statistics.pstdev(scores)


def _tag_matches(tag: str, edital_words: set) -> bool:
    """A tag conta se pelo menos metade das palavras dela está no edital."""
    words = _plain_words(tag)
    return bool(words) and len(words & edital_words) * 2 >= len(words)


def common_themes(professor: Professor, edital: dict) -> List[str]:
    """Áreas da própria pessoa que aparecem no edital."""
    edital_words = _plain_words(edital_text(edital))
    return [t for t in getattr(professor, "temas", []) if _tag_matches(t, edital_words)]


def relevant_projects(
    professor: Professor, edital: dict, limit: int = MAX_RELEVANT_PROJECTS
) -> List[ProjectRef]:
    """Seleciona até `limit` projetos reais do docente com sobreposição lexical ao edital."""
    edital_words = _plain_words(edital_text(edital))
    scored: List[Tuple[int, bool, int, ProjectRef]] = []
    for proj in getattr(professor, "projetos", []) or []:
        proj_text = " ".join([proj.titulo, proj.descricao, " ".join(proj.temas)])
        overlap = len(_plain_words(proj_text) & edital_words)
        if overlap > 0:
            scored.append((overlap, proj.ano_fim is None, proj.ano_inicio or 0, proj))
    scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    return [item[3] for item in scored[:limit]]


def relevant_articles(
    professor: Professor, edital: dict, limit: int = MAX_RELEVANT_ARTICLES
) -> List[str]:
    """Até `limit` títulos de artigos da pessoa com palavras em comum com o edital."""
    edital_words = _plain_words(edital_text(edital))
    scored = []
    for index, title in enumerate(getattr(professor, "artigos", []) or []):
        overlap = len(_plain_words(title) & edital_words)
        if overlap > 0:
            scored.append((-overlap, index, title))
    scored.sort()
    return [title for _, _, title in scored[:limit]]


def recommend(
    editais: Sequence[dict],
    professors: Sequence[Professor],
    vectors: Dict[str, List[float]],
    today: date,
    reference: Optional[Sequence[dict]] = None,
) -> List[Recomendacao]:
    """
    Uma Recomendacao por edital de `editais` com ao menos uma pessoa aderente com
    evidência concreta (projeto, artigo ou tema em comum).
    """
    max_professors = int(_env_number(MAX_PROFESSORS_ENV, DEFAULT_MAX_PROFESSORS, int))
    floor = _env_number(MIN_THRESHOLD_ENV, DEFAULT_MIN_THRESHOLD)

    profs = [(p, vectors.get(text_key(p.texto))) for p in professors]
    profs = [(p, v) for p, v in profs if v is not None]

    candidates_editais = []
    for edital in editais:
        if not eligible_edital(edital, today):
            continue
        vector = vectors.get(text_key(edital_text(edital)))
        if vector is not None:
            candidates_editais.append((edital, vector))
    if not profs or not candidates_editais:
        return []

    ref_vectors = [ev for _, ev in candidates_editais]
    seen = {text_key(edital_text(e)) for e, _ in candidates_editais}
    for edital in reference or []:
        key = text_key(edital_text(edital))
        if key not in seen and key in vectors and eligible_edital(edital, today):
            ref_vectors.append(vectors[key])
            seen.add(key)
    ref_raw = [[cosine(ev, pv) for _, pv in profs] for ev in ref_vectors]
    prof_mean = [statistics.mean(row[j] for row in ref_raw) for j in range(len(profs))]
    grand = statistics.mean(statistics.mean(row) for row in ref_raw)
    raw = ref_raw[: len(candidates_editais)]
    edital_mean = [statistics.mean(row) for row in raw]

    result: List[Recomendacao] = []
    for i, (edital, _) in enumerate(candidates_editais):
        adjusted = [raw[i][j] - prof_mean[j] - edital_mean[i] + grand for j in range(len(profs))]
        limit = threshold(adjusted)
        minima = (edital.get("elegibilidade") or {}).get("titulacao_minima") or ""
        chosen: List[Indicacao] = []
        for j, (professor, _) in enumerate(profs):
            if not (degree_ok(professor, minima) and raw[i][j] >= floor and adjusted[j] > 0 and adjusted[j] >= limit):
                continue
            indicacao = Indicacao(
                professor=professor,
                score=adjusted[j],
                projetos_relevantes=relevant_projects(professor, edital),
                temas_em_comum=common_themes(professor, edital),
                artigos_relevantes=relevant_articles(professor, edital),
            )
            if indicacao.has_evidence:
                chosen.append(indicacao)
        chosen.sort(key=lambda ind: (-round(ind.score, 4), ind.professor.nome))
        if chosen:
            result.append(Recomendacao(edital, chosen[:max_professors], limit))
    return result
