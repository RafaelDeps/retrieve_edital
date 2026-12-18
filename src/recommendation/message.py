"""
Mensagens da recomendação semanal no Slack (spec 020; contrato em
`specs/020-recomendacao-slack/contracts/slack_message.md`).

Cada edital recomendado (brasileiro ou Horizon Europe) vira o rascunho de um
e-mail em mrkdwn, numa `DeliveryUnit` própria:
- assunto;
- explicação e linha fixa (órgão · prazo · valor · link);
- pessoas com o porquê;
- convite com as lacunas [data] e [data/local/link];
- links e assinatura.

O lembrete dos que fecham logo é uma unidade à parte. Uma mensagem maior que o
limite é dividida entre blocos, nunca no meio de um, com "(parte i/n)". Todo
texto vindo de dados passa por `escape` (`&`, `<`, `>`), para não virar menção
nem link.
"""

import logging
import os
from dataclasses import dataclass, field
from datetime import date
from typing import List, Optional, Sequence

from src.recommendation.editorial import EditorialBrief, SignatureConfig
from src.recommendation.horizon_profiles import ProjectRef
from src.recommendation.matcher import CONTINUOUS_FLOW, Indicacao, Recomendacao, closing_date

logger = logging.getLogger(__name__)

MESSAGE_LIMIT_ENV = "RECOMENDACAO_SLACK_LIMITE_CARACTERES"
DEFAULT_MESSAGE_LIMIT = 3900
PART_MARKER = "(parte {i}/{n})"
MAX_THEMES_IN_EVIDENCE = 3
MAX_PROJECTS_IN_EVIDENCE = 2
DEGREE_NAME = {
    "doutorado": "Doutorado",
    "mestrado": "Mestrado",
    "especializacao": "Especialização",
    "graduacao": "Graduação",
    "ensino_medio": "Ensino médio",
}
GREETING = "Prezados professores e professoras,"
OPEN_LIST = "A lista não é fechada. Outros colegas com experiência no tema são bem-vindos."
INVITATION = (
    "Quem tiver interesse em participar pode responder a este e-mail até [data] com uma breve "
    "descrição de como pode contribuir. Faremos uma reunião de articulação em [data/local/link]."
)

CONTINUOUS_LABEL = "fluxo contínuo"
NO_DEADLINE_LABEL = "prazo não informado"

KIND_EDITAL = "edital"
KIND_HORIZON = "horizon"
KIND_REMINDER = "reminder"


@dataclass
class DeliveryUnit:
    kind: str  # "edital", "horizon", "reminder"
    parts: List[str] = field(default_factory=list)
    edital_link: Optional[str] = None
    edital_nome: Optional[str] = None


def message_limit() -> int:
    raw = (os.getenv(MESSAGE_LIMIT_ENV) or "").strip()
    try:
        value = int(raw) if raw else DEFAULT_MESSAGE_LIMIT
    except ValueError:
        value = DEFAULT_MESSAGE_LIMIT
    return value if value > 0 else DEFAULT_MESSAGE_LIMIT


def escape(text: object) -> str:
    """Escape do Slack para texto vindo de dados: `&`, `<` e `>`."""
    return str(text or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def link(url: str, label: str) -> str:
    return f"<{escape(url)}|{label}>"


def deadline_label(edital: dict) -> str:
    if (edital.get("modalidade") or "") == CONTINUOUS_FLOW:
        return CONTINUOUS_LABEL
    closing = closing_date(edital)
    return closing.strftime("%d/%m/%Y") if closing else NO_DEADLINE_LABEL


def fixed_line(edital: dict, brief: EditorialBrief) -> str:
    """órgão · prazo · valor (se houver) · Ver edital."""
    orgao = edital.get("orgão_fomento") or edital.get("orgao_fomento") or ""
    deadline = deadline_label(edital)
    pieces = [escape(orgao)] if orgao else []
    pieces.append(deadline if deadline in (CONTINUOUS_LABEL, NO_DEADLINE_LABEL) else f"prazo {deadline}")
    if brief.valor:
        pieces.append(escape(brief.valor))
    url = (edital.get("link") or "").strip()
    if url:
        pieces.append(link(url, "Ver edital"))
    return " · ".join(pieces)


def _project_period(proj: ProjectRef) -> str:
    if proj.ano_inicio and proj.ano_fim:
        return f"({proj.ano_inicio})" if proj.ano_inicio == proj.ano_fim else f"({proj.ano_inicio}–{proj.ano_fim})"
    if proj.ano_inicio:
        return f"(desde {proj.ano_inicio})"
    return f"(até {proj.ano_fim})" if proj.ano_fim else ""


def _project_verb(proj: ProjectRef, today: date) -> str:
    finished = proj.ano_fim is not None and proj.ano_fim < today.year
    if proj.papel == "coordena":
        return "coordenou" if finished else "coordena"
    return "participou de" if finished else "atua em"


def evidence_text(ind: Indicacao, today: date) -> str:
    """Contingência do porquê: temas em comum e projetos; sem eles, o artigo."""
    pieces = []
    if ind.temas_em_comum:
        pieces.append("atua em " + ", ".join(escape(t) for t in ind.temas_em_comum[:MAX_THEMES_IN_EVIDENCE]))
    projects = [
        f'{_project_verb(p, today)} "{escape(p.titulo)}" {_project_period(p)}'.strip()
        for p in ind.projetos_relevantes[:MAX_PROJECTS_IN_EVIDENCE]
    ]
    if projects:
        pieces.append(" e ".join(projects))
    if not pieces and ind.artigos_relevantes:
        pieces.append(f'publicou "{escape(ind.artigos_relevantes[0])}"')
    return "; ".join(pieces)


def _degree(ind: Indicacao) -> str:
    name = DEGREE_NAME.get(ind.professor.titulacao or "")
    if not name:
        return ""
    course = ind.professor.curso_titulacao
    return f" ({name} em {escape(course)})" if course else f" ({name})"


def format_professor_evidence(ind: Indicacao, today: date) -> str:
    """`• *Nome* (Titulação em curso) – porquê`; sem porquê da IA, as evidências."""
    reason = escape(ind.porque) if ind.porque else evidence_text(ind, today)
    line = f"• *{escape(ind.professor.nome)}*{_degree(ind)}"
    return f"{line} – {reason}" if reason else line


def editorial_blocks(
    rec: Recomendacao,
    brief: EditorialBrief,
    today: date,
    campus: str,
    signature: Optional[SignatureConfig] = None,
) -> List[str]:
    """Os blocos do rascunho, na ordem do contrato; a divisão em partes só corta entre eles."""
    sig = signature or SignatureConfig.from_env()
    edital = rec.edital
    horizon_url = escape(sig.horizon_url)
    blocks = [
        f"*Assunto:* {escape(brief.assunto)}",
        GREETING,
        f"{escape(brief.explicacao)}\n{fixed_line(edital, brief)}",
        (
            f"Um levantamento no Horizon, o observatório de pesquisa do Ifes ({horizon_url}), "
            f"identificou docentes do campus {escape(campus)} que poderiam compor a proposta:"
        ),
    ]
    blocks.extend(format_professor_evidence(ind, today) for ind in rec.indicacoes)
    blocks.extend([OPEN_LIST, INVITATION])
    links = []
    url = (edital.get("link") or "").strip()
    if url:
        links.append(f"Página da chamada: {escape(url)}")
    links.append(f"Horizon: {horizon_url}")
    links.append(f"Portal de Editais: {escape(sig.portal_url)}")
    if brief.email_duvidas:
        orgao = escape(edital.get("orgão_fomento") or edital.get("orgao_fomento") or "órgão de fomento")
        links.append(f"Dúvidas ({orgao}): {escape(brief.email_duvidas)}")
    blocks.append("\n".join(links))
    if sig.has_signature:
        sig_lines = [line for line in (sig.nome, sig.setor, sig.email) if line]
        blocks.append("Atenciosamente,\n\n" + "\n".join(escape(line) for line in sig_lines))
    return blocks


def _join(blocks: Sequence[str]) -> str:
    """Itens de lista ficam em linhas seguidas (logo após o título da lista); o resto, com linha em branco."""
    text = ""
    for block in blocks:
        last_line = text.rsplit("\n", 1)[-1]
        if text and block.startswith("• ") and (last_line.startswith("• ") or last_line.endswith(":")):
            text += "\n" + block
        elif text:
            text += "\n\n" + block
        else:
            text = block
    return text


def _shrink(block: str, budget: int) -> str:
    if len(block) <= budget:
        return block
    cut = block[: budget - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > budget // 2 else cut).rstrip() + "…"


def split_blocks(blocks: Sequence[str], limit: Optional[int] = None) -> List[str]:
    """Junta os blocos em partes de até `limit` caracteres, sem cortar nenhum bloco."""
    limit = limit or message_limit()
    if len(_join(blocks)) <= limit:
        return [_join(blocks)]
    budget = max(100, limit - len("\n" + PART_MARKER.format(i=99, n=99)))
    groups: List[List[str]] = []
    current: List[str] = []
    for block in blocks:
        block = _shrink(block, budget)
        if current and len(_join(current + [block])) > budget:
            groups.append(current)
            current = []
        current.append(block)
    if current:
        groups.append(current)
    total = len(groups)
    return [f"{_join(group)}\n{PART_MARKER.format(i=i, n=total)}" for i, group in enumerate(groups, 1)]


def render_editorial_message(
    rec: Recomendacao,
    brief: EditorialBrief,
    today: date,
    campus: str = "Serra",
    signature: Optional[SignatureConfig] = None,
) -> str:
    """O rascunho inteiro, numa só peça (a prévia e os testes usam)."""
    return _join(editorial_blocks(rec, brief, today, campus, signature))


def reminder_text(editais: Sequence[dict], days: int, portal_url: Optional[str] = None) -> str:
    lines = [f"*Lembrete:* editais já recomendados que fecham nos próximos {days} dias:"]
    for edital in editais:
        line = f"• {escape(edital.get('nome'))} — prazo {deadline_label(edital)}"
        url = (edital.get("link") or "").strip()
        lines.append(f"{line} · {link(url, 'Ver edital')}" if url else line)
    portal = portal_url or SignatureConfig.from_env().portal_url
    lines.append(f"Portal de Editais: {escape(portal)}")
    return "\n".join(lines)


def build_delivery_units(
    main: Sequence[tuple],  # Sequence[Tuple[Recomendacao, EditorialBrief]]
    horizon: Sequence[tuple],  # Sequence[Tuple[Recomendacao, EditorialBrief]]
    reminder: Sequence[dict],
    today: date,
    campus: str,
    reminder_days: int = 7,
    signature: Optional[SignatureConfig] = None,
    limit: Optional[int] = None,
) -> List[DeliveryUnit]:
    """
    Uma unidade por edital brasileiro, depois uma por chamada Horizon Europe e, por
    fim, o lembrete (só se houver). Semana sem nada: nenhuma unidade.
    """
    sig = signature or SignatureConfig.from_env()
    units: List[DeliveryUnit] = []
    for kind, batch in ((KIND_EDITAL, main), (KIND_HORIZON, horizon)):
        for rec, brief in batch:
            blocks = editorial_blocks(rec, brief, today, campus, sig)
            units.append(
                DeliveryUnit(
                    kind=kind,
                    edital_link=rec.edital.get("link"),
                    edital_nome=rec.edital.get("nome") or "",
                    parts=split_blocks(blocks, limit),
                )
            )
    if reminder:
        text = reminder_text(reminder, reminder_days, sig.portal_url)
        units.append(DeliveryUnit(kind=KIND_REMINDER, parts=split_blocks(text.split("\n"), limit)))
    return units
