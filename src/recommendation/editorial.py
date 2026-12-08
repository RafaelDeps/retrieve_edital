"""
Composição editorial das recomendações de editais no Telegram (feature 001).

Separa a síntese de fatos do edital (`EditorialBrief`) da renderização HTML em
`message.py`, com dois compositores:
- `LLMEditorialComposer`: síntese estruturada (JSON) via Gemini/Mistral, validando
  fatos sensíveis (como e-mail de dúvidas) contra o texto de origem e caindo
  automaticamente na contingência em caso de erro ou ausência de chave.
- `DeterministicEditorialComposer`: contingência 100% offline a partir dos campos
  estruturados do edital (FR-018), sem inventar valores, datas ou contatos.
"""

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Protocol

from src.recommendation.matcher import CONTINUOUS_FLOW, Recomendacao, closing_date

logger = logging.getLogger(__name__)

SIGNATURE_NAME_ENV = "RECOMENDACAO_ASSINATURA_NOME"
SIGNATURE_SECTOR_ENV = "RECOMENDACAO_ASSINATURA_SETOR"
SIGNATURE_EMAIL_ENV = "RECOMENDACAO_ASSINATURA_EMAIL"
HORIZON_URL_ENV = "RECOMENDACAO_HORIZON_URL"

DEFAULT_SIGNATURE_NAME = "Paulo Sérgio dos Santos Júnior"
DEFAULT_SIGNATURE_SECTOR = "Diretoria de Pesquisa, Pós-Graduação e Extensão – Campus Serra"
DEFAULT_SIGNATURE_EMAIL = "dppge.serra@ifes.edu.br"
DEFAULT_HORIZON_URL = "https://ifesserra-lab.github.io/horizon/"

ORIGIN_AI = "ia"
ORIGIN_FALLBACK = "contingencia"

_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_ISO_DATE_PATTERN = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(.*)$")
_SUMMARY_MAX_CHARS = 500


@dataclass
class ThematicLine:
    titulo: str
    detalhes: str = ""


@dataclass
class DeadlineItem:
    data_hora: str
    evento: str


@dataclass
class EditorialBrief:
    subject: str
    resumo_executivo: str
    linhas: List[ThematicLine] = field(default_factory=list)
    aderencia_campus: str = ""
    direcionamento_pratico: str = ""
    prazos: List[DeadlineItem] = field(default_factory=list)
    fluxo_continuo: bool = False
    email_duvidas: str = ""
    areas_relacionadas: List[str] = field(default_factory=list)
    origem_sintese: str = ORIGIN_FALLBACK


@dataclass
class SignatureConfig:
    nome: str = DEFAULT_SIGNATURE_NAME
    setor: str = DEFAULT_SIGNATURE_SECTOR
    email: str = DEFAULT_SIGNATURE_EMAIL
    horizon_url: str = DEFAULT_HORIZON_URL

    @classmethod
    def from_env(cls) -> "SignatureConfig":
        def _read(env_name: str, default: str) -> str:
            raw = os.getenv(env_name)
            return default if raw is None else raw.strip()

        return cls(
            nome=_read(SIGNATURE_NAME_ENV, DEFAULT_SIGNATURE_NAME),
            setor=_read(SIGNATURE_SECTOR_ENV, DEFAULT_SIGNATURE_SECTOR),
            email=_read(SIGNATURE_EMAIL_ENV, DEFAULT_SIGNATURE_EMAIL),
            horizon_url=_read(HORIZON_URL_ENV, DEFAULT_HORIZON_URL) or DEFAULT_HORIZON_URL,
        )

    @property
    def has_signature(self) -> bool:
        return bool(self.nome or self.setor or self.email)


class IEditorialComposer(Protocol):
    def compose(
        self,
        rec: Recomendacao,
        campus: str,
        today: date,
        document_text: str = "",
    ) -> EditorialBrief: ...


def _clean_line(text: Any) -> str:
    return " ".join(str(text or "").split()).strip()


def _format_schedule_date(raw_date: Any) -> str:
    text = _clean_line(raw_date)
    if not text:
        return ""
    match = _ISO_DATE_PATTERN.match(text)
    if match:
        year, month, day, rest = match.groups()
        rest = rest.strip()
        return f"{day}/{month}/{year} {rest}".strip()
    return text


def extract_verified_email(source_text: str, candidate: str = "") -> str:
    """Retorna o e-mail somente se constar literalmente no texto de origem do edital."""
    haystack = (source_text or "").lower()
    cand = _clean_line(candidate).strip(".,;:()<>")
    if cand and _EMAIL_PATTERN.fullmatch(cand) and cand.lower() in haystack:
        return cand
    match = _EMAIL_PATTERN.search(source_text or "")
    return match.group(0) if match else ""


def _source_corpus(edital: dict, document_text: str = "") -> str:
    parts = [
        str(edital.get("nome") or ""),
        str(edital.get("descrição") or ""),
        str((edital.get("elegibilidade") or {}).get("requisitos_resumo") or ""),
        document_text or "",
    ]
    return "\n".join(p for p in parts if p)


def _derive_related_areas(edital: dict) -> List[str]:
    eleg = edital.get("elegibilidade") or {}
    raw = list(eleg.get("areas_conhecimento") or []) + list(edital.get("tags") or [])
    areas: List[str] = []
    seen: set = set()
    for item in raw:
        clean = _clean_line(item)
        if not clean:
            continue
        low = clean.lower()
        if low in ("não reembolsável", "reembolsável", "todo brasil", "icts", "ict", "empresa", "startup"):
            continue
        if low.startswith("receita:"):
            continue
        if low not in seen:
            seen.add(low)
            areas.append(clean)
        if len(areas) >= 4:
            break
    return areas


def _extract_deadlines(edital: dict) -> List[DeadlineItem]:
    items: List[DeadlineItem] = []
    seen: set = set()
    for entry in edital.get("cronograma") or []:
        if not isinstance(entry, dict):
            continue
        data_fmt = _format_schedule_date(entry.get("data"))
        evento = _clean_line(entry.get("evento"))
        if not data_fmt or not evento:
            continue
        key = (data_fmt.lower(), evento.lower())
        if key not in seen:
            seen.add(key)
            items.append(DeadlineItem(data_hora=data_fmt, evento=evento))
    if not items:
        closing = closing_date(edital)
        if closing:
            items.append(
                DeadlineItem(
                    data_hora=closing.strftime("%d/%m/%Y"),
                    evento="submissão das propostas",
                )
            )
    return items


def _short_summary(text: str, limit: int = _SUMMARY_MAX_CHARS) -> str:
    clean = _clean_line(text)
    if len(clean) <= limit:
        return clean
    cut = clean[: limit - 1]
    period = cut.rfind(". ")
    if period > limit // 2:
        return cut[: period + 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip(" ,;:-") + "…"


class DeterministicEditorialComposer:
    """Composição 100% offline e determinística a partir dos dados já coletados do edital."""

    def compose(
        self,
        rec: Recomendacao,
        campus: str,
        today: date,
        document_text: str = "",
    ) -> EditorialBrief:
        edital = rec.edital
        nome = _clean_line(edital.get("nome")) or "Chamada pública aberta"
        orgao = _clean_line(edital.get("orgão_fomento") or edital.get("orgao_fomento"))
        subject = f"Oportunidade {orgao}: {nome}" if orgao and orgao.lower() not in nome.lower() else f"Oportunidade: {nome}"

        descricao = _clean_line(edital.get("descrição"))
        if descricao:
            resumo = _short_summary(descricao)
        else:
            prefix = f"O órgão {orgao} abriu" if orgao else "Foi aberta"
            resumo = f'{prefix} a chamada "{nome}".'

        fluxo_continuo = (edital.get("modalidade") or "") == CONTINUOUS_FLOW
        prazos = [] if fluxo_continuo else _extract_deadlines(edital)
        corpus = _source_corpus(edital, document_text)
        email_duvidas = extract_verified_email(corpus)
        areas = _derive_related_areas(edital)

        aderencia = f"Avaliamos que esta chamada representa uma oportunidade relevante para o Campus {campus}."
        requisitos = _clean_line((edital.get("elegibilidade") or {}).get("requisitos_resumo"))
        direcionamento = f"Requisitos destacados no edital: {requisitos}" if requisitos else ""

        return EditorialBrief(
            subject=subject,
            resumo_executivo=resumo,
            linhas=[],
            aderencia_campus=aderencia,
            direcionamento_pratico=direcionamento,
            prazos=prazos,
            fluxo_continuo=fluxo_continuo,
            email_duvidas=email_duvidas,
            areas_relacionadas=areas,
            origem_sintese=ORIGIN_FALLBACK,
        )


SYSTEM_EDITORIAL = (
    "Você redige resumos editoriais factuais de editais de fomento em português do Brasil "
    "para a Diretoria de Pesquisa de um campus do IFES enviar aos professores. "
    "REGRA ABSOLUTA: use APENAS fatos presentes no texto do edital e nos perfis fornecidos. "
    "NUNCA invente valores financeiros, datas, horários, linhas/grupos, exigências de parceria "
    "ou e-mails de contato. Se uma informação não constar na fonte, deixe o campo vazio."
)

_JSON_BLOCK_PATTERN = re.compile(r"\{.*\}", re.DOTALL)
DEFAULT_GEMINI_EDITORIAL_MODEL = "gemini-3.5-flash-lite"


def _build_editorial_prompt(
    rec: Recomendacao, campus: str, today: date, document_text: str = ""
) -> str:
    edital = rec.edital
    profs_summary = [
        f"- {ind.professor.nome}: projetos={[p.titulo for p in ind.projetos_relevantes]}, temas={ind.temas_em_comum[:3]}"
        for ind in rec.indicacoes
    ]
    groups_summary = [
        f"- {g.grupo.sigla or g.grupo.nome}: {g.evidencia}" for g in rec.grupos
    ]
    payload = {
        "data_referencia": today.isoformat(),
        "campus": campus,
        "edital": {
            "nome": edital.get("nome") or "",
            "orgao_fomento": edital.get("orgão_fomento") or edital.get("orgao_fomento") or "",
            "modalidade": edital.get("modalidade") or "",
            "data_abertura": edital.get("data_abertura") or "",
            "data_encerramento": edital.get("data_encerramento") or "",
            "cronograma": edital.get("cronograma") or [],
            "tags": edital.get("tags") or [],
            "elegibilidade": edital.get("elegibilidade") or {},
            "descricao": (edital.get("descrição") or "")[:6000],
        },
        "texto_documento_principal": (document_text or "")[:18000],
        "docentes_aderentes": profs_summary,
        "grupos_aderentes": groups_summary,
    }
    return (
        "Gere APENAS um objeto JSON válido (sem markdown extra) com as chaves:\n"
        '{\n'
        '  "subject": "Oportunidade <Órgão>: <resumo curto com valores se existirem na fonte>",\n'
        '  "resumo_executivo": "1 parágrafo claro com órgãos/parceiros, título, valor global, tipo de recurso, elegibilidade e duração (somente o que constar na fonte)",\n'
        '  "linhas": [{"titulo": "Grupo/Linha ...", "detalhes": "valor global e faixa por proposta se houver"}],\n'
        '  "aderencia_campus": "1 frase situando qual linha ou tema do edital representa oportunidade para o Campus <campus>",\n'
        '  "direcionamento_pratico": "1 parágrafo conectando as competências do campus ao edital e destacando exigências reais de parceria/porte presentes no edital (ou vazio se não houver)",\n'
        '  "prazos": [{"data_hora": "dd/mm/aaaa ou dd/mm/aaaa, às HHh", "evento": "descrição do marco"}],\n'
        '  "fluxo_continuo": true/false,\n'
        '  "email_duvidas": "e-mail oficial de dúvidas APENAS se aparecer literalmente no texto, senão vazio",\n'
        '  "areas_relacionadas": ["área 1", "área 2"]\n'
        '}\n\n'
        f"Dados de entrada:\n{json.dumps(payload, ensure_ascii=False)}"
    )


def _parse_json_object(raw_text: str) -> Dict[str, Any]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.IGNORECASE).strip()
    match = _JSON_BLOCK_PATTERN.search(text)
    if not match:
        raise ValueError("resposta da IA sem objeto JSON")
    data = json.loads(match.group(0))
    if not isinstance(data, dict):
        raise ValueError("JSON retornado pela IA não é um objeto")
    return data


def _sanitize_brief(
    data: Dict[str, Any],
    fallback: EditorialBrief,
    source_text: str,
) -> EditorialBrief:
    subject = _clean_line(data.get("subject"))
    if subject.lower().startswith("subject:"):
        subject = subject[len("subject:") :].strip()
    subject = subject or fallback.subject

    resumo = _clean_line(data.get("resumo_executivo")) or fallback.resumo_executivo
    aderencia = _clean_line(data.get("aderencia_campus")) or fallback.aderencia_campus
    direcionamento = _clean_line(data.get("direcionamento_pratico"))

    linhas: List[ThematicLine] = []
    for item in data.get("linhas") or []:
        if isinstance(item, dict):
            titulo = _clean_line(item.get("titulo"))
            detalhes = _clean_line(item.get("detalhes"))
            if titulo:
                linhas.append(ThematicLine(titulo=titulo, detalhes=detalhes))

    fluxo_continuo = bool(data.get("fluxo_continuo")) or fallback.fluxo_continuo
    prazos: List[DeadlineItem] = []
    if not fluxo_continuo:
        for item in data.get("prazos") or []:
            if isinstance(item, dict):
                dh = _format_schedule_date(item.get("data_hora"))
                ev = _clean_line(item.get("evento"))
                if dh and ev:
                    prazos.append(DeadlineItem(data_hora=dh, evento=ev))
        if not prazos:
            prazos = fallback.prazos

    # Rigor factual (FR-012 / FR-014): e-mail só entra se existir literalmente no texto de origem.
    candidate_email = _clean_line(data.get("email_duvidas"))
    email_duvidas = extract_verified_email(source_text, candidate_email)

    areas = [
        _clean_line(a)
        for a in (data.get("areas_relacionadas") or [])
        if _clean_line(a)
    ][:4] or fallback.areas_relacionadas

    return EditorialBrief(
        subject=subject,
        resumo_executivo=resumo,
        linhas=linhas,
        aderencia_campus=aderencia,
        direcionamento_pratico=direcionamento,
        prazos=prazos,
        fluxo_continuo=fluxo_continuo,
        email_duvidas=email_duvidas,
        areas_relacionadas=areas,
        origem_sintese=ORIGIN_AI,
    )


class LLMEditorialComposer:
    """
    Síntese editorial estruturada via LLM (Gemini por padrão; Mistral opcional),
    com validação factual e delegação automática para `DeterministicEditorialComposer`
    em caso de ausência de chave, erro de rede, cota ou JSON inválido (FR-018).
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        fallback: Optional[IEditorialComposer] = None,
        llm_call=None,
    ):
        self.api_key = api_key if api_key is not None else (os.getenv("GEMINI_API_KEY") or "").strip()
        self.model = model or (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_EDITORIAL_MODEL).strip()
        self.fallback = fallback or DeterministicEditorialComposer()
        self._llm_call = llm_call

    def _call_provider(self, prompt: str) -> str:
        if self._llm_call is not None:
            return self._llm_call(SYSTEM_EDITORIAL, prompt)
        provider = (os.getenv("LLM_PROVIDER") or "gemini").strip().lower()
        if provider == "mistral":
            mistral_key = (os.getenv("MISTRAL_API_KEY") or "").strip()
            if not mistral_key:
                raise RuntimeError("MISTRAL_API_KEY ausente")
            from mistralai import Mistral

            client = Mistral(api_key=mistral_key)
            model_name = (os.getenv("MISTRAL_LLM_MODEL") or "ministral-14b-latest").strip()
            resp = client.chat.complete(
                model=model_name,
                messages=[
                    {"role": "system", "content": SYSTEM_EDITORIAL},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.1,
            )
            return str(resp.choices[0].message.content or "")

        if not self.api_key:
            raise RuntimeError("GEMINI_API_KEY ausente")
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=self.api_key)
        response = client.models.generate_content(
            model=self.model,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_EDITORIAL,
                temperature=0.1,
                response_mime_type="application/json",
            ),
        )
        return str(getattr(response, "text", "") or "")

    def compose(
        self,
        rec: Recomendacao,
        campus: str,
        today: date,
        document_text: str = "",
    ) -> EditorialBrief:
        fallback_brief = self.fallback.compose(rec, campus, today, document_text)
        try:
            prompt = _build_editorial_prompt(rec, campus, today, document_text)
            raw = self._call_provider(prompt)
            parsed = _parse_json_object(raw)
            corpus = _source_corpus(rec.edital, document_text)
            return _sanitize_brief(parsed, fallback_brief, corpus)
        except Exception as exc:  # noqa: BLE001 - qualquer falha ativa contingência (FR-018)
            logger.warning(
                "Síntese editorial por IA indisponível para %s (%s): usando contingência determinística.",
                rec.edital.get("nome") or rec.edital.get("link"),
                type(exc).__name__,
            )
            return fallback_brief
