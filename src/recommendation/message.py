"""
Renderização e divisão das mensagens semanais no Telegram (spec 012 / feature 001).

Cada novo edital recomendado (brasileiro ou Horizon Europe) é montado como uma
`DeliveryUnit` editorial independente seguindo o contrato em
`contracts/telegram_editorial_message.md`. Quando uma unidade ultrapassa
`PART_LIMIT` (3900 chars, folga sob o limite de 4096 do Telegram), ela é dividida
em quebras de parágrafo ou item de lista com numeração `(Parte i/N)` sem truncar
palavras, listas ou URLs. Todo texto de dados passa por escape de HTML.
"""

import html
import logging
from dataclasses import dataclass, field
from datetime import date
from typing import List, Optional, Sequence

from src.recommendation.editorial import EditorialBrief, SignatureConfig
from src.recommendation.horizon_profiles import ProjectRef
from src.recommendation.matcher import (
    CONTINUOUS_FLOW,
    GroupIndicacao,
    Indicacao,
    Recomendacao,
    closing_date,
)

logger = logging.getLogger(__name__)

PART_LIMIT = 3900
EMPTY_WEEK = "Sem editais novos nesta semana."
FALLBACK_AREAS_TEXT = "áreas relacionadas à chamada"
DEGREE_LABEL = {
    "doutorado": "exige doutorado",
    "mestrado": "exige mestrado",
    "especializacao": "exige especialização",
    "graduacao": "exige graduação",
    "ensino_medio": "exige ensino médio",
}


@dataclass
class DeliveryUnit:
    kind: str  # "header", "divider", "edital", "reminder"
    parts: List[str] = field(default_factory=list)
    edital_link: Optional[str] = None
    edital_nome: Optional[str] = None


def escape(text: str) -> str:
    return html.escape(str(text or ""), quote=False)


def deadline_label(edital: dict) -> str:
    if (edital.get("modalidade") or "") == CONTINUOUS_FLOW:
        return "fluxo contínuo"
    closing = closing_date(edital)
    return closing.strftime("%d/%m/%Y") if closing else "sem prazo informado"


def _format_project_period(proj: ProjectRef) -> str:
    if proj.ano_inicio and proj.ano_fim:
        if proj.ano_inicio == proj.ano_fim:
            return f"({proj.ano_inicio})"
        return f"({proj.ano_inicio}–{proj.ano_fim})"
    if proj.ano_inicio:
        return f"(desde {proj.ano_inicio})"
    if proj.ano_fim:
        return f"(até {proj.ano_fim})"
    return ""


def _format_project_verb(proj: ProjectRef, today: date) -> str:
    if proj.papel == "coordena":
        if proj.ano_fim is not None and proj.ano_fim < today.year:
            return "coordenou"
        return "coordena"
    if proj.ano_fim is not None and proj.ano_fim < today.year:
        return "participou de"
    return "atua em"


def format_professor_evidence(ind: Indicacao, today: date) -> str:
    """Formata 1 linha factual de docente usando projetos reais ou áreas do Horizon."""
    nome = escape(ind.professor.nome)
    aviso = f" ({escape(ind.aviso)})" if ind.aviso else ""

    if ind.projetos_relevantes:
        by_verb: List[tuple] = []
        for proj in ind.projetos_relevantes[:2]:
            verb = _format_project_verb(proj, today)
            period = _format_project_period(proj)
            quoted = f'"{escape(proj.titulo)}"'
            piece = f"{quoted} {period}".strip()
            by_verb.append((verb, piece))
        if len(by_verb) == 2 and by_verb[0][0] == by_verb[1][0]:
            detail = f"{by_verb[0][0]} {by_verb[0][1]} e {by_verb[1][1]}"
        else:
            detail = " e ".join(f"{verb} {piece}" for verb, piece in by_verb)
        return f"• {nome}{aviso} – {detail}"

    if ind.temas_em_comum:
        areas = ", ".join(escape(t) for t in ind.temas_em_comum[:3])
        return f"• {nome}{aviso} – atua em {areas}"

    if ind.motivo:
        return f"• {nome}{aviso} – {escape(ind.motivo)}"

    return f"• {nome}{aviso}"


def format_group_evidence(group_ind: GroupIndicacao) -> str:
    """Formata 1 linha factual de grupo/laboratório de pesquisa do campus."""
    label = escape(group_ind.grupo.sigla or group_ind.grupo.nome)
    if group_ind.evidencia:
        return f"• {label} – {escape(group_ind.evidencia)}"
    return f"• {label}"


def _format_areas_sentence(brief: EditorialBrief, edital: dict) -> str:
    areas = list(brief.areas_relacionadas or [])
    if not areas:
        eleg = edital.get("elegibilidade") or {}
        areas = [str(a).strip() for a in (eleg.get("areas_conhecimento") or []) if str(a).strip()][:3]
    if not areas:
        areas = [str(t).strip() for t in (edital.get("tags") or []) if str(t).strip()][:3]
    if not areas:
        return FALLBACK_AREAS_TEXT
    escaped = [escape(a) for a in areas[:3]]
    if len(escaped) == 1:
        return escaped[0]
    return ", ".join(escaped[:-1]) + f" ou {escaped[-1]}"


def render_editorial_message(
    rec: Recomendacao,
    brief: EditorialBrief,
    today: date,
    signature: Optional[SignatureConfig] = None,
) -> str:
    """Renderiza a mensagem editorial completa em HTML seguro para o Telegram."""
    sig = signature or SignatureConfig.from_env()
    edital = rec.edital
    sections: List[str] = []

    sections.append(f"<b>Subject: {escape(brief.subject)}</b>")
    sections.append("Prezados professores e professoras,")
    sections.append(escape(brief.resumo_executivo))

    if brief.linhas:
        lines_block = ["A chamada tem as seguintes linhas:"]
        for linha in brief.linhas:
            if linha.detalhes:
                lines_block.append(f"• {escape(linha.titulo)} ({escape(linha.detalhes)})")
            else:
                lines_block.append(f"• {escape(linha.titulo)}")
        sections.append("\n".join(lines_block))

    horizon_url = escape(sig.horizon_url)
    intro_horizon = (
        f"{escape(brief.aderencia_campus)} Um levantamento no Horizon, o observatório de pesquisa "
        f"do Ifes ({horizon_url}), identificou docentes e grupos do campus que poderiam compor a proposta:"
    ).strip()
    sections.append(intro_horizon)

    competencias = [format_professor_evidence(ind, today) for ind in rec.indicacoes]
    competencias.extend(format_group_evidence(g) for g in rec.grupos)
    if competencias:
        sections.append("\n".join(competencias))

    areas_text = _format_areas_sentence(brief, edital)
    sections.append(
        f"A lista não é fechada. Outros colegas com experiência em {areas_text} são bem-vindos."
    )

    if brief.direcionamento_pratico:
        sections.append(escape(brief.direcionamento_pratico))

    prazos_lines = ["Prazos:"]
    if brief.fluxo_continuo:
        prazos_lines.append("• Fluxo contínuo (submissão aberta sem data fixa de encerramento)")
    elif brief.prazos:
        for item in brief.prazos:
            prazos_lines.append(f"• {escape(item.data_hora)} – {escape(item.evento)}")
    else:
        prazos_lines.append("• Prazo não informado no edital")
    sections.append("\n".join(prazos_lines))

    sections.append(
        "Quem tiver interesse em participar pode responder a este e-mail até [data] com uma breve "
        "descrição de como pode contribuir. Faremos uma reunião de articulação em [data/local/link]."
    )

    links_lines: List[str] = []
    link = (edital.get("link") or "").strip()
    if link:
        links_lines.append(f"Página da chamada: {escape(link)}")
    links_lines.append(f"Horizon: {horizon_url}")
    if brief.email_duvidas:
        orgao = escape(edital.get("orgão_fomento") or edital.get("orgao_fomento") or "órgão de fomento")
        links_lines.append(f"Dúvidas ({orgao}): {escape(brief.email_duvidas)}")
    sections.append("\n".join(links_lines))

    if sig.has_signature:
        sig_lines = [line for line in (sig.nome, sig.setor, sig.email) if line]
        sections.append("Atenciosamente,\n\n" + "\n".join(escape(line) for line in sig_lines))

    return "\n\n".join(section for section in sections if section)


def split_editorial_parts(text: str, limit: int = PART_LIMIT) -> List[str]:
    """
    Divide uma mensagem editorial em partes de até `limit` caracteres, cortando
    apenas em quebras de parágrafo (`\\n\\n`) ou item de lista (`\\n`). Numera
    com `(Parte i/N)` somente quando `N > 1`.
    """
    if len(text) <= limit:
        return [text]

    marker_room = len("\n(Parte 99/99)")
    budget = max(100, limit - marker_room)

    paragraphs = text.split("\n\n")
    parts: List[str] = []
    current = ""

    def _flush() -> None:
        nonlocal current
        if current:
            parts.append(current)
            current = ""

    for para in paragraphs:
        candidate = f"{current}\n\n{para}" if current else para
        if len(candidate) <= budget:
            current = candidate
            continue

        if current:
            _flush()

        if len(para) <= budget:
            current = para
            continue

        # Parágrafo/lista isolado maior que o orçamento: divide por quebra de linha.
        for line in para.split("\n"):
            line_candidate = f"{current}\n{line}" if current else line
            if len(line_candidate) <= budget:
                current = line_candidate
            else:
                if current:
                    _flush()
                if len(line) <= budget:
                    current = line
                else:
                    # Fallback extremo para linha única gigantesca: quebra em espaço.
                    words = line.split(" ")
                    chunk = ""
                    for word in words:
                        wc = f"{chunk} {word}" if chunk else word
                        if len(wc) <= budget:
                            chunk = wc
                        else:
                            if chunk:
                                parts.append(chunk)
                            chunk = word
                    current = chunk

    _flush()
    if len(parts) > 1:
        total = len(parts)
        parts = [f"{part}\n(Parte {i}/{total})" for i, part in enumerate(parts, 1)]
    return parts


def edital_block(rec: Recomendacao) -> str:
    """Bloco compacto legado (mantido para compatibilidade com testes existentes)."""
    edital = rec.edital
    minima = (edital.get("elegibilidade") or {}).get("titulacao_minima") or ""
    head = f"<b>{escape(edital.get('nome'))}</b>"
    info = f"Prazo: {deadline_label(edital)}"
    if minima in DEGREE_LABEL:
        info += f" · {DEGREE_LABEL[minima]}"
    lines = [head, info]
    for ind in rec.indicacoes:
        nome = escape(ind.professor.nome)
        if ind.aviso:
            nome += f" ({escape(ind.aviso)})"
        lines.append(f"• {nome} — {escape(ind.motivo)}" if ind.motivo else f"• {nome}")
    link = (edital.get("link") or "").strip()
    if link:
        lines.append(f'<a href="{html.escape(link, quote=True)}">Ver edital</a>')
    return "\n".join(lines)


def reminder_block(editais: Sequence[dict], days: int) -> str:
    lines = [f"⏰ <b>Fecham nos próximos {days} dias</b> (já recomendados)"]
    for edital in editais:
        lines.append(f"• {escape(edital.get('nome'))} — prazo {deadline_label(edital)}")
    return "\n".join(lines)


def header(today: date, campus: str, new_count: int) -> str:
    return (
        f"📬 <b>Editais recomendados — semana de {today.strftime('%d/%m/%Y')}</b>\n"
        f"Campus {escape(campus)} · {new_count} edita{'l novo' if new_count == 1 else 'is novos'}"
    )


def build_delivery_units(
    main: Sequence[tuple],  # Sequence[Tuple[Recomendacao, EditorialBrief]]
    horizon: Sequence[tuple],  # Sequence[Tuple[Recomendacao, EditorialBrief]]
    reminder: Sequence[dict],
    today: date,
    campus: str,
    reminder_days: int = 7,
    signature: Optional[SignatureConfig] = None,
    limit: int = PART_LIMIT,
) -> List[DeliveryUnit]:
    """
    Constrói unidades independentes de entrega ao Telegram:
    cabeçalho semanal, 1 unidade editorial por edital brasileiro, divisor +
    1 unidade editorial por chamada Horizon Europe, e bloco compacto de lembretes.
    """
    sig = signature or SignatureConfig.from_env()
    total_new = len(main) + len(horizon)
    head_text = header(today, campus, total_new)
    if total_new == 0:
        head_text = f"{head_text}\n\n{EMPTY_WEEK}"
    units: List[DeliveryUnit] = [DeliveryUnit(kind="header", parts=[head_text])]

    for rec, brief in main:
        rendered = render_editorial_message(rec, brief, today, signature=sig)
        units.append(
            DeliveryUnit(
                kind="edital",
                edital_link=rec.edital.get("link"),
                edital_nome=rec.edital.get("nome") or "",
                parts=split_editorial_parts(rendered, limit=limit),
            )
        )

    if horizon:
        divider = (
            f"🇪🇺 <b>Horizon Europe</b> (exige consórcio europeu) — "
            f"{len(horizon)} melhor{'' if len(horizon) == 1 else 'es'} "
            f"combinaç{'ão' if len(horizon) == 1 else 'ões'}"
        )
        units.append(DeliveryUnit(kind="divider", parts=[divider]))
        for rec, brief in horizon:
            rendered = render_editorial_message(rec, brief, today, signature=sig)
            units.append(
                DeliveryUnit(
                    kind="edital",
                    edital_link=rec.edital.get("link"),
                    edital_nome=rec.edital.get("nome") or "",
                    parts=split_editorial_parts(rendered, limit=limit),
                )
            )

    if reminder:
        rem_text = reminder_block(reminder, reminder_days)
        units.append(DeliveryUnit(kind="reminder", parts=split_editorial_parts(rem_text, limit=limit)))

    return units


def build_blocks(
    main: Sequence[Recomendacao],
    horizon: Sequence[Recomendacao],
    reminder: Sequence[dict],
    today: date,
    campus: str,
    reminder_days: int = 7,
) -> List[str]:
    """Compatibilidade legada: blocos compactos em ordem."""
    blocks = [header(today, campus, len(main) + len(horizon))]
    if not main and not horizon:
        blocks.append(EMPTY_WEEK)
    blocks.extend(edital_block(rec) for rec in main)
    if horizon:
        blocks.append(
            f"🇪🇺 <b>Horizon Europe</b> (exige consórcio europeu) — "
            f"{len(horizon)} melhor{'' if len(horizon) == 1 else 'es'} combinaç{'ão' if len(horizon) == 1 else 'ões'}"
        )
        blocks.extend(edital_block(rec) for rec in horizon)
    if reminder:
        blocks.append(reminder_block(reminder, reminder_days))
    return blocks


def split_parts(blocks: Sequence[str], limit: int = PART_LIMIT) -> List[str]:
    """Junta os blocos em partes de até `limit`, sem cortar bloco; numera se > 1."""
    marker_room = len("\n(Parte 99/99)")
    budget = limit - marker_room
    parts: List[str] = []
    current = ""
    for block in blocks:
        if len(block) > budget:
            logger.warning("Bloco maior que o limite do Telegram; cortado nas linhas.")
            block = _shrink(block, budget)
        candidate = f"{current}\n\n{block}" if current else block
        if len(candidate) > budget and current:
            parts.append(current)
            current = block
        else:
            current = candidate
    if current:
        parts.append(current)
    if len(parts) > 1:
        parts = [f"{part}\n(Parte {i}/{len(parts)})" for i, part in enumerate(parts, 1)]
    return parts


def _shrink(block: str, budget: int) -> str:
    lines = block.split("\n")
    while len("\n".join(lines)) > budget and len(lines) > 3:
        lines.pop(-2)
    return "\n".join(lines)[:budget]
