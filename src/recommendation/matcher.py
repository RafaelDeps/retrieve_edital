"""
Quem recomendar para cada edital (spec 012 / feature 001).

1. Filtros: edital aberto com prazo ≥ hoje + 3 dias (ou fluxo contínuo) e
   titulação do professor ≥ a exigida (desconhecida passa, com aviso).
2. Semelhança: cosseno entre o vetor do edital e o do perfil (docentes e grupos).
3. Centragem dupla para docentes: da semelhança bruta tiram-se a média do
   professor (contra todos os editais) e a do edital (contra todos os professores).
4. Limite: semelhança bruta ≥ LIMITE_MINIMO e ajustada ≥ DESVIOS × desvio das
   ajustadas do edital (só quem se destaca).
5. Até RECOMENDACAO_MAX_PROFESSORES (padrão 8) docentes e RECOMENDACAO_MAX_GRUPOS
   (padrão 3) grupos de pesquisa aderentes; no empate de docentes, Lattes primeiro.

Os motivos e evidências (projetos relevantes e temas em comum) saem só dos dados
reais do Horizon, sem IA.
"""

import os
import statistics
import unicodedata
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from src.recommendation.embeddings import cosine, text_key
from src.recommendation.horizon_profiles import Professor, ProjectRef, ResearchGroup, degree_rank

MIN_THRESHOLD_ENV = "RECOMENDACAO_LIMITE_MINIMO"
DEVIATIONS_ENV = "RECOMENDACAO_DESVIOS"
MAX_PROFESSORS_ENV = "RECOMENDACAO_MAX_PROFESSORES"
MAX_GROUPS_ENV = "RECOMENDACAO_MAX_GRUPOS"
MIN_DAYS_ENV = "RECOMENDACAO_PRAZO_MINIMO_DIAS"
DEFAULT_MIN_THRESHOLD = 0.6
DEFAULT_DEVIATIONS = 1.5
DEFAULT_MAX_PROFESSORS = 8
DEFAULT_MAX_GRUPOS = 3
DEFAULT_MIN_DAYS = 3

CONTINUOUS_FLOW = "fluxo-contínuo"
HORIZON_SOURCE = "horizon"
EDITAL_DESCRIPTION_CHARS = 2000
REASON_MAX_CHARS = 120
ITEM_TITLE_MAX_CHARS = 60
ITEM_KIND_FALLBACK = "trabalho"
MIN_WORD_LENGTH = 4
MAX_RELEVANT_PROJECTS = 2
NO_DEGREE_WARNING = "sem Lattes no Horizon: confirmar titulação"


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
class GroupIndicacao:
    grupo: ResearchGroup
    score: float
    evidencia: str


@dataclass
class Indicacao:
    professor: Professor
    score: float
    motivo: str
    aviso: str = ""
    projetos_relevantes: List[ProjectRef] = field(default_factory=list)
    temas_em_comum: List[str] = field(default_factory=list)


@dataclass
class Recomendacao:
    edital: dict
    indicacoes: List[Indicacao] = field(default_factory=list)
    limite: float = 0.0
    grupos: List[GroupIndicacao] = field(default_factory=list)

    @property
    def best_score(self) -> float:
        scores = [i.score for i in self.indicacoes] + [g.score for g in self.grupos]
        return max(scores, default=0.0)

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


def degree_ok(professor: Professor, titulacao_minima: str) -> Tuple[bool, str]:
    """(pode ser indicado, aviso)."""
    aviso = "" if professor.titulacao else NO_DEGREE_WARNING
    if not titulacao_minima:
        return True, aviso
    if professor.titulacao is None:
        return True, NO_DEGREE_WARNING
    return degree_rank(professor.titulacao) >= degree_rank(titulacao_minima), ""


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


def evidence(professor: Professor, edital: dict) -> Tuple[List[str], str]:
    """(tags em comum, item do perfil com mais palavras em comum): o porquê da indicação."""
    temas, best, _ = _evidence(professor, edital)
    return temas, best


def _evidence(professor: Professor, edital: dict) -> Tuple[List[str], str, str]:
    edital_words = _plain_words(edital_text(edital))
    temas = [t for t in getattr(professor, "temas", []) if _tag_matches(t, edital_words)]
    kinds = getattr(professor, "tipos_itens", []) or []
    best, best_kind, best_overlap = "", "", 0
    for index, item in enumerate(professor.itens):
        overlap = len(_plain_words(item) & edital_words)
        if overlap > best_overlap:
            best, best_overlap = item, overlap
            best_kind = kinds[index] if index < len(kinds) else ITEM_KIND_FALLBACK
    return temas, best, best_kind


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


def group_evidence(group: ResearchGroup, edital: dict) -> str:
    """Retorna resumo curto factual das áreas/competências do grupo em comum com o edital."""
    edital_words = _plain_words(edital_text(edital))
    matched_tags = [t for t in group.temas if _tag_matches(t, edital_words)]
    if matched_tags:
        if group.descricao:
            return ", ".join(matched_tags[:4])
        return ", ".join(matched_tags[:4])
    desc_overlap = len(_plain_words(f"{group.nome} {group.descricao}") & edital_words)
    if desc_overlap > 0:
        if group.descricao:
            return group.descricao.rstrip(".")
        if group.temas:
            return ", ".join(group.temas[:4])
        return group.nome
    return ""


def _short_title(title: str) -> str:
    title = " ".join((title or "").split())
    if len(title) <= ITEM_TITLE_MAX_CHARS:
        return title
    cut = title[: ITEM_TITLE_MAX_CHARS - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > ITEM_TITLE_MAX_CHARS // 2 else cut).rstrip(" ,;:-") + "…"


def reason(professor: Professor, edital: dict) -> str:
    """Formação + as tags em comum (ou o item do perfil mais próximo do edital)."""
    parts = []
    if professor.titulacao in ("doutorado", "mestrado") and professor.curso_titulacao:
        nivel = "Doutorado" if professor.titulacao == "doutorado" else "Mestrado"
        parts.append(f"{nivel} em {professor.curso_titulacao}")
    temas, best, kind = _evidence(professor, edital)
    if temas:
        parts.append("temas: " + ", ".join(temas[:3]))
    elif best:
        parts.append(f'{kind}: "{_short_title(best)}"')
    text = "; ".join(parts)
    return text if len(text) <= REASON_MAX_CHARS else text[: REASON_MAX_CHARS - 1].rstrip() + "…"


def _match_groups_for_edital(
    edital: dict,
    edital_vector: List[float],
    group_vectors: List[Tuple[ResearchGroup, List[float]]],
    floor: float,
    max_groups: int,
) -> List[GroupIndicacao]:
    if not group_vectors:
        return []
    chosen: List[GroupIndicacao] = []
    for group, gv in group_vectors:
        sim = cosine(edital_vector, gv)
        if sim < floor:
            continue
        ev = group_evidence(group, edital)
        if ev:
            chosen.append(GroupIndicacao(grupo=group, score=sim, evidencia=ev))
    chosen.sort(key=lambda g: (-round(g.score, 4), g.grupo.sigla or g.grupo.nome))
    return chosen[:max_groups]


def recommend(
    editais: Sequence[dict],
    professors: Sequence[Professor],
    vectors: Dict[str, List[float]],
    today: date,
    reference: Optional[Sequence[dict]] = None,
    groups: Optional[Sequence[ResearchGroup]] = None,
) -> List[Recomendacao]:
    """
    Uma Recomendacao por edital de `editais` com ao menos um docente ou grupo
    aderente com evidência concreta (`bool(indicacoes or grupos)`).
    """
    max_professors = int(_env_number(MAX_PROFESSORS_ENV, DEFAULT_MAX_PROFESSORS, int))
    max_groups = int(_env_number(MAX_GROUPS_ENV, DEFAULT_MAX_GRUPOS, int))
    floor = _env_number(MIN_THRESHOLD_ENV, DEFAULT_MIN_THRESHOLD)

    profs = [(p, vectors.get(text_key(p.texto))) for p in professors]
    profs = [(p, v) for p, v in profs if v is not None]
    group_vecs = [(g, vectors.get(text_key(g.texto))) for g in (groups or [])]
    group_vecs = [(g, v) for g, v in group_vecs if v is not None]

    candidates_editais = []
    for edital in editais:
        if not eligible_edital(edital, today):
            continue
        vector = vectors.get(text_key(edital_text(edital)))
        if vector is not None:
            candidates_editais.append((edital, vector))
    if (not profs and not group_vecs) or not candidates_editais:
        return []

    raw: List[List[float]] = []
    prof_mean: List[float] = []
    edital_mean: List[float] = []
    grand = 0.0
    if profs:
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
    for i, (edital, ev) in enumerate(candidates_editais):
        chosen: List[Indicacao] = []
        limit = 0.0
        if profs:
            adjusted = [raw[i][j] - prof_mean[j] - edital_mean[i] + grand for j in range(len(profs))]
            limit = threshold(adjusted)
            minima = (edital.get("elegibilidade") or {}).get("titulacao_minima") or ""
            for j, (professor, _) in enumerate(profs):
                ok, aviso = degree_ok(professor, minima)
                temas_match, best_item = evidence(professor, edital)
                if ok and raw[i][j] >= floor and adjusted[j] > 0 and adjusted[j] >= limit and (temas_match or best_item):
                    chosen.append(
                        Indicacao(
                            professor=professor,
                            score=adjusted[j],
                            motivo=reason(professor, edital),
                            aviso=aviso,
                            projetos_relevantes=relevant_projects(professor, edital),
                            temas_em_comum=temas_match,
                        )
                    )
            chosen.sort(key=lambda ind: (-round(ind.score, 4), not ind.professor.tem_lattes, ind.professor.nome))
        chosen_groups = _match_groups_for_edital(edital, ev, group_vecs, floor, max_groups)
        if chosen or chosen_groups:
            result.append(Recomendacao(edital, chosen[:max_professors], limit, chosen_groups))
    return result
