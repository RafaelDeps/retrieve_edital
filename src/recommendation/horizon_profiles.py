"""
Perfis das pessoas a partir do Horizon ETL (specs 012 e 020).

O Horizon ETL (ifesserra-lab/horizon_etl) publica toda semana um zip público com
os pesquisadores e projetos do IFES. Daqui saem as pessoas do campus configurado
que têm Lattes, com titulação concluída, projetos estruturados (título, papel,
período), artigos, áreas do conhecimento e texto de perfil.

Spec 020: o perfil usa só o que é da pessoa. Grupos de pesquisa não entram nas
tags, nas descrições nem no texto, e quem não tem Lattes fica de fora (os nomes
vão para o resumo da execução).

Uma cópia reduzida, só com o que é usado, fica em `registry/` e serve de reserva
quando o download falha (retrocompatível com reservas antigas).
"""

import hashlib
import io
import json
import logging
import os
import re
import tempfile
import unicodedata
import zipfile
from dataclasses import asdict, dataclass, field, fields
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import requests

logger = logging.getLogger(__name__)

HORIZON_EXPORT_URL = (
    "https://github.com/ifesserra-lab/horizon_etl/raw/main/data/exports/exports_canonical.zip"
)
HORIZON_URL_ENV = "HORIZON_EXPORT_URL"
RESEARCHERS_MEMBER = "researchers_only_canonical.json"
INITIATIVES_MEMBER = "initiatives_canonical.json"
MAX_TAGS = 60
DESCRIPTION_CHARS = 250
RESUME_SUMMARY_CHARS = 400
CAMPUS_ENV = "RECOMENDACAO_CAMPUS"
DEFAULT_CAMPUS = "Serra"
RESERVE_FILENAME = "horizon_researchers_serra.json"
DOWNLOAD_TIMEOUT_SEC = 120

PROFILE_MAX_CHARS = 6000
MAX_PROJECTS = 20
MAX_ARTICLES = 20
MAX_ADVISORSHIPS = 10

ORIGIN_HORIZON = "horizon"
ORIGIN_RESERVE = "reserva"
ORIGIN_NONE = "nenhuma"

DEGREE_ORDER = ("ensino_medio", "graduacao", "especializacao", "mestrado", "doutorado")
DEGREE_MAP = {
    "doutorado": "doutorado",
    "mestrado": "mestrado",
    "mestrado profissional": "mestrado",
    "especializacao": "especializacao",
    "aperfeicoamento": "especializacao",
    "graduacao": "graduacao",
    "ensino medio (2o grau)": "ensino_medio",
    "ensino medio": "ensino_medio",
    "curso tecnico/profissionalizante": "ensino_medio",
}

_YEAR_PATTERN = re.compile(r"\b(19\d{2}|20\d{2}|21\d{2})\b")


@dataclass
class ProjectRef:
    titulo: str
    papel: str = ""
    ano_inicio: Optional[int] = None
    ano_fim: Optional[int] = None
    descricao: str = ""
    temas: List[str] = field(default_factory=list)


@dataclass
class Professor:
    nome: str
    campus: str
    titulacao: Optional[str]
    curso_titulacao: str
    tem_lattes: bool
    itens: List[str] = field(default_factory=list)
    texto: str = ""
    hash: str = ""
    temas: List[str] = field(default_factory=list)
    tipos_itens: List[str] = field(default_factory=list)
    projetos: List[ProjectRef] = field(default_factory=list)
    resumo: str = ""
    artigos: List[str] = field(default_factory=list)


def _plain(text: Any) -> str:
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return " ".join(plain.lower().split())


def _parse_year(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    if isinstance(value, int) and not isinstance(value, bool):
        return value if 1900 <= value <= 2199 else None
    match = _YEAR_PATTERN.search(str(value))
    return int(match.group(1)) if match else None


def degree_rank(titulacao: Optional[str]) -> int:
    return DEGREE_ORDER.index(titulacao) if titulacao in DEGREE_ORDER else -1


def degree_of(education: List[Dict[str, Any]]) -> Tuple[Optional[str], str]:
    """(titulação, curso) da maior formação concluída; (None, "") sem nenhuma."""
    best, course = None, ""
    for entry in education or []:
        if not entry.get("end_year"):
            continue  # em andamento não conta
        titulacao = DEGREE_MAP.get(_plain(entry.get("degree")))
        if titulacao and degree_rank(titulacao) > degree_rank(best):
            best, course = titulacao, clean_course(entry.get("course_name") or "")
    return best, course


def fix_text(value: Any) -> str:
    """
    Espaços colapsados e mojibake desfeito ("InovaÃ§Ã£o" → "Inovação"), que
    aparece em parte dos títulos do Horizon (prévia real de 27/11/2026).
    """
    text = " ".join(str(value or "").split())
    if "Ã" in text or "Â" in text:
        try:
            text = text.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            pass
    return text


COURSE_PREFIXES = (
    "curso de ",
    "pos-graduacao em ",
    "programa de pos-graduacao em ",
    "doutorado em ",
    "mestrado em ",
    "doctorado en ",
    "mestrado profissional em ",
    "phd in ",
    "ph.d. in ",
    "master in ",
    "master of science in ",
)


def clean_course(course: str) -> str:
    """ "Doutorado em Educação" vira "Educação": o nível já vai no motivo."""
    text = fix_text(course)
    changed = True
    while changed:
        changed = False
        for prefix in COURSE_PREFIXES:
            if _plain(text).startswith(prefix):
                text = text[len(prefix) :].strip()
                changed = True
    return text


def _names(items: Any, key: str = "name", limit: Optional[int] = None) -> List[str]:
    names = []
    for item in items or []:
        value = fix_text((item.get(key) if isinstance(item, dict) else item) or "")
        if value and value not in names:
            names.append(value)
    return names[:limit] if limit else names


def _by_id(items: Any) -> Dict[Any, dict]:
    return {
        item.get("id"): item
        for item in items or []
        if isinstance(item, dict) and item.get("id") is not None
    }


def _tags_of(entry: Optional[dict]) -> List[str]:
    return _names((entry or {}).get("knowledge_areas"))


def _infer_project_role(
    prof_name: str, item: Dict[str, Any], linked: Optional[Dict[str, Any]]
) -> str:
    role_raw = _plain(item.get("role") or (linked or {}).get("role") or "")
    if "coord" in role_raw or "lider" in role_raw or "responsavel" in role_raw:
        return "coordena"
    if role_raw in ("membro", "participante", "pesquisador", "colaborador"):
        return "participa"
    coord = (linked or {}).get("coordinator") or item.get("coordinator")
    if isinstance(coord, dict):
        coord = coord.get("name") or ""
    if coord and _plain(coord) == _plain(prof_name):
        return "coordena"
    return ""


def _build_project_refs(
    prof_name: str,
    raw_initiatives: Any,
    initiatives_by_id: Dict[Any, dict],
) -> List[ProjectRef]:
    refs: List[ProjectRef] = []
    seen: set = set()
    for item in raw_initiatives or []:
        if isinstance(item, dict):
            linked = initiatives_by_id.get(item.get("id"))
            title = fix_text(item.get("name") or (linked or {}).get("name") or "")
            ano_inicio = _parse_year(
                item.get("start_year")
                or item.get("start_date")
                or (linked or {}).get("start_year")
                or (linked or {}).get("start_date")
            )
            ano_fim = _parse_year(
                item.get("end_year")
                or item.get("end_date")
                or (linked or {}).get("end_year")
                or (linked or {}).get("end_date")
            )
            papel = _infer_project_role(prof_name, item, linked)
            desc = fix_text((linked or {}).get("description") or item.get("description") or "")[
                :DESCRIPTION_CHARS
            ]
            temas = _tags_of(linked) or _tags_of(item)
        else:
            title = fix_text(item)
            ano_inicio, ano_fim, papel, desc, temas = None, None, "", "", []
        key = _plain(title)
        if not title or key in seen:
            continue
        seen.add(key)
        refs.append(
            ProjectRef(
                titulo=title,
                papel=papel,
                ano_inicio=ano_inicio,
                ano_fim=ano_fim,
                descricao=desc,
                temas=temas,
            )
        )
    refs.sort(
        key=lambda p: (
            p.ano_fim is None,
            p.ano_fim or 0,
            p.ano_inicio or 0,
        ),
        reverse=True,
    )
    return refs[:MAX_PROJECTS]


def build_professor(
    record: Dict[str, Any],
    initiatives: Optional[Dict[Any, dict]] = None,
) -> Professor:
    """
    Perfil com as TAGS como base: áreas da pessoa e dos projetos dela, das mais
    frequentes para as menos. Depois, resumo, formação, projetos (com descrição),
    artigos e orientações. Nada vem dos grupos de pesquisa (spec 020).
    """
    initiatives = initiatives or {}
    nome = fix_text(record.get("name"))
    titulacao, curso = degree_of(record.get("academic_education") or [])
    articles = sorted(record.get("articles") or [], key=lambda a: a.get("year") or 0, reverse=True)
    projetos = _names(record.get("initiatives"), limit=MAX_PROJECTS)
    project_refs = _build_project_refs(nome, record.get("initiatives"), initiatives)
    artigos = _names(articles, key="title", limit=MAX_ARTICLES)
    orientacoes = _names(record.get("advisorships"), limit=MAX_ADVISORSHIPS)
    cursos = [clean_course(c) for c in _names(record.get("academic_education"), key="course_name")]
    resumo = fix_text(record.get("resume"))

    linked_projects = [
        initiatives.get(i.get("id")) for i in record.get("initiatives") or [] if isinstance(i, dict)
    ]
    counts: Dict[str, int] = {}
    order: List[str] = []
    for tag in (
        _names(record.get("knowledge_areas"))
        + [t for entry in linked_projects for t in _tags_of(entry)]
    ):
        key = _plain(tag)
        if key not in counts:
            order.append(tag)
            counts[key] = 0
        counts[key] += 1
    temas = sorted(order, key=lambda t: -counts[_plain(t)])[:MAX_TAGS]

    def short(entry: Optional[dict]) -> str:
        desc = fix_text((entry or {}).get("description"))
        return desc[:DESCRIPTION_CHARS]

    descricoes = [d for d in (short(e) for e in linked_projects[:MAX_PROJECTS]) if d]

    blocks = [
        ("Temas", temas),
        ("Resumo", [resumo] if resumo else []),
        ("Formação", cursos),
        ("Projetos", projetos),
        ("Descrições", descricoes),
        ("Artigos", artigos),
        ("Orientações", orientacoes),
    ]
    texto = "\n".join(f"{label}: {'; '.join(values)}" for label, values in blocks if values)
    texto = texto[:PROFILE_MAX_CHARS]
    return Professor(
        nome=nome,
        campus=((record.get("campus") or {}).get("name") or "").strip(),
        titulacao=titulacao,
        curso_titulacao=curso,
        tem_lattes=bool(resumo or record.get("academic_education")),
        itens=projetos + artigos + orientacoes,
        tipos_itens=["projeto"] * len(projetos)
        + ["artigo"] * len(artigos)
        + ["orientação"] * len(orientacoes),
        texto=texto,
        hash=hashlib.sha256(texto.encode("utf-8")).hexdigest(),
        temas=temas,
        projetos=project_refs,
        resumo=resumo[:RESUME_SUMMARY_CHARS],
        artigos=artigos,
    )


def campus_name() -> str:
    return (os.getenv(CAMPUS_ENV) or DEFAULT_CAMPUS).strip() or DEFAULT_CAMPUS


def _campus_records(records: Optional[List[Dict[str, Any]]], campus: str) -> List[Dict[str, Any]]:
    wanted = _plain(campus)
    return [
        record
        for record in records or []
        if isinstance(record, dict) and _plain((record.get("campus") or {}).get("name")) == wanted
    ]


def professors_from_records(
    records: List[Dict[str, Any]],
    campus: str,
    initiatives: Optional[List[dict]] = None,
) -> List[Professor]:
    """Pessoas do campus com Lattes (spec 020: quem não tem Lattes fica de fora)."""
    by_initiative = _by_id(initiatives)
    professors = [build_professor(record, by_initiative) for record in _campus_records(records, campus)]
    return [p for p in professors if p.nome and p.texto and p.tem_lattes]


def without_lattes(records: List[Dict[str, Any]], campus: str) -> List[str]:
    """Nomes das pessoas do campus ignoradas por não terem Lattes no Horizon."""
    names = []
    for record in _campus_records(records, campus):
        if not (record.get("resume") or record.get("academic_education")):
            name = fix_text(record.get("name"))
            if name and name not in names:
                names.append(name)
    return names


def download_researchers(
    url: Optional[str] = None, session=None, timeout: int = DOWNLOAD_TIMEOUT_SEC
) -> Dict[str, List[Dict[str, Any]]]:
    """
    Baixa o zip do Horizon: {"researchers", "initiatives"}. Os projetos são
    opcionais (sem eles, o perfil fica sem as tags deles).
    """
    url = url or os.getenv(HORIZON_URL_ENV) or HORIZON_EXPORT_URL
    response = (session or requests).get(url, timeout=timeout)
    response.raise_for_status()
    result: Dict[str, List[Dict[str, Any]]] = {}
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        names = set(archive.namelist())
        for key, member in (
            ("researchers", RESEARCHERS_MEMBER),
            ("initiatives", INITIATIVES_MEMBER),
        ):
            if member not in names:
                if key == "researchers":
                    raise KeyError(member)
                logger.warning("Horizon sem %s: perfis sem essas tags.", member)
                result[key] = []
                continue
            with archive.open(member) as handle:
                data = json.load(handle)
            if not isinstance(data, list):
                raise ValueError(f"formato inesperado em {member}")
            result[key] = data
    return result


def _save_reserve(
    path: Path,
    professors: List[Professor],
    campus: str,
    today: date,
    ignored: Optional[Sequence[str]] = None,
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "baixado_em": today.isoformat(),
        "campus": campus,
        "professores": [asdict(p) for p in professors],
        "ignorados_sem_lattes": list(ignored or []),
    }
    with tempfile.NamedTemporaryFile(
        "w", dir=path.parent, delete=False, encoding="utf-8", suffix=".tmp"
    ) as tmp:
        json.dump(payload, tmp, ensure_ascii=False, indent=1)
    os.replace(tmp.name, path)


def _deserialize_professor(data: Dict[str, Any]) -> Professor:
    raw = dict(data)
    raw_projects = raw.get("projetos") or []
    raw["projetos"] = [
        p if isinstance(p, ProjectRef) else ProjectRef(**p)
        for p in raw_projects
        if isinstance(p, (dict, ProjectRef))
    ]
    raw.setdefault("resumo", "")
    return Professor(**raw)


def _load_reserve_payload(path: Path, campus: str) -> Tuple[List[Professor], List[str]]:
    """(pessoas com Lattes, ignorados). Cópias antigas com "grupos" continuam legíveis."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return [], []
    if _plain(payload.get("campus")) != _plain(campus):
        return [], []
    known = {f.name for f in fields(Professor)}
    professors, ignored = [], list(payload.get("ignorados_sem_lattes") or [])
    for raw in payload.get("professores") or []:
        professor = _deserialize_professor({k: v for k, v in raw.items() if k in known})
        if professor.tem_lattes:
            professors.append(professor)
        elif professor.nome not in ignored:
            ignored.append(professor.nome)
    return professors, ignored


def load_profiles(
    registry_dir: str = "registry",
    today: Optional[date] = None,
    downloader=download_researchers,
    campus: Optional[str] = None,
) -> Tuple[List[Professor], List[str], str]:
    """
    (pessoas, ignorados sem Lattes, origem). Download bom: grava a reserva. Falha:
    usa a reserva da semana anterior; sem ela, devolve listas vazias com origem
    "nenhuma".
    """
    campus = campus or campus_name()
    reserve = Path(registry_dir) / RESERVE_FILENAME
    try:
        data = downloader()
        if isinstance(data, list):
            data = {"researchers": data}
        researchers = data.get("researchers") or []
        professors = professors_from_records(researchers, campus, data.get("initiatives"))
        ignored = without_lattes(researchers, campus)
        if not professors:
            raise ValueError(f"nenhum professor do campus {campus} no arquivo do Horizon")
    except (requests.RequestException, zipfile.BadZipFile, KeyError, ValueError) as exc:
        logger.error("Horizon ETL indisponível (%s): %s", type(exc).__name__, exc)
        professors, ignored = _load_reserve_payload(reserve, campus)
        if professors:
            logger.warning("Usando a cópia da semana anterior: %s pessoas.", len(professors))
            return professors, ignored, ORIGIN_RESERVE
        return [], [], ORIGIN_NONE
    _save_reserve(reserve, professors, campus, today or date.today(), ignored=ignored)
    return professors, ignored, ORIGIN_HORIZON


def load_professors(
    registry_dir: str = "registry",
    today: Optional[date] = None,
    downloader=download_researchers,
    campus: Optional[str] = None,
) -> Tuple[List[Professor], str]:
    """Compatibilidade com chamadores existentes: devolve apenas (pessoas, origem)."""
    professors, _, origin = load_profiles(
        registry_dir=registry_dir, today=today, downloader=downloader, campus=campus
    )
    return professors, origin
