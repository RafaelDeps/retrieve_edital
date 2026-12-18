"""
Composição editorial da recomendação semanal (spec 012, revista na spec 020).

Separa os fatos de cada edital (`EditorialBrief`) da renderização em `message.py`.
Há dois compositores:
- `LLMEditorialComposer`: um pedido à IA por edital (Gemini, nível gratuito;
  Mistral opcional). Ele devolve a explicação do edital em 2–3 frases, o valor, o
  e-mail de dúvidas e uma frase de porquê para cada pessoa indicada.
  - O valor e o e-mail só são aceitos se aparecerem no texto de origem.
  - Um porquê só é aceito se citar uma evidência real da própria pessoa
    (`accept_reason`). O que for recusado cai na lista de evidências.
- `DeterministicEditorialComposer`: a contingência, 100% offline, a partir dos
  campos já coletados do edital, sem inventar valores, datas ou contatos.
"""

import json
import logging
import os
import re
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Dict, List, Optional, Protocol

from src.recommendation.horizon_terms import english_terms, translate_areas, translate_terms
from src.recommendation.matcher import Indicacao, Recomendacao

logger = logging.getLogger(__name__)

SIGNATURE_NAME_ENV = "RECOMENDACAO_ASSINATURA_NOME"
SIGNATURE_SECTOR_ENV = "RECOMENDACAO_ASSINATURA_SETOR"
SIGNATURE_EMAIL_ENV = "RECOMENDACAO_ASSINATURA_EMAIL"
HORIZON_URL_ENV = "RECOMENDACAO_HORIZON_URL"
PORTAL_URL_ENV = "RECOMENDACAO_PORTAL_URL"

DEFAULT_SIGNATURE_NAME = "Paulo Sérgio dos Santos Júnior"
DEFAULT_SIGNATURE_SECTOR = "Diretoria de Pesquisa, Pós-Graduação e Extensão – Campus Serra"
DEFAULT_SIGNATURE_EMAIL = "dppge.serra@ifes.edu.br"
DEFAULT_HORIZON_URL = "https://ifesserra-lab.github.io/horizon/"
# Site de editais da organização: vai no fim de toda mensagem (ajuste de 18/12/2026).
DEFAULT_PORTAL_URL = "https://ifesserra-lab.github.io/portal_edital/"

ORIGIN_AI = "ia"
ORIGIN_FALLBACK = "contingencia"

HORIZON_SUBJECT_PREFIX = "[Horizon Europe – exige consórcio europeu]"
EXPLANATION_MAX_CHARS = 600
EXPLANATION_MAX_SENTENCES = 3
REASON_MAX_CHARS = 320
REASON_MAX_SENTENCES = 2
MIN_TITLE_WINDOW_WORDS = 5
VALUE_MAX_CHARS = 80
DOCUMENT_PROMPT_CHARS = 18000
DESCRIPTION_PROMPT_CHARS = 6000

_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SENTENCE_END = re.compile(r"[.!?]+(?=\s|$)")
_NUMBER_PATTERN = re.compile(r"\d[\d.,]*\d|\d")
_JSON_BLOCK_PATTERN = re.compile(r"\{.*\}", re.DOTALL)
# Trecho entre aspas no porquê: tem de ser copiado de uma evidência da pessoa, sem alteração.
_QUOTED_PATTERN = re.compile(r'["“”«»]([^"“”«»]{3,})["“”«»]')
# Artigo se publica; não se coordena (ajuste de 18/12/2026).
_ARTICLE_WRONG_VERB = re.compile(r"\b(coordena|coordenou|coordenava|dirige|dirigiu)\s+(?:(?:o|um|do|de)\s+)?artigo", re.IGNORECASE)
REASON_NO_EVIDENCE = "sem evidência da pessoa"
REASON_ALTERED_QUOTE = "título entre aspas diferente da evidência"
REASON_WRONG_VERB = "verbo errado para artigo"
DEFAULT_GEMINI_EDITORIAL_MODEL = "gemini-3.5-flash-lite"
# Sobrecarga momentânea do provedor (HTTP 503 / ServerError): tenta de novo, com teto.
TRANSIENT_RETRIES = 2
TRANSIENT_WAIT_S = 5.0


def _is_transient(exc: Exception) -> bool:
    text = f"{type(exc).__name__} {exc}"
    return "ServerError" in text or "503" in text or "UNAVAILABLE" in text


@dataclass
class EditorialBrief:
    assunto: str
    explicacao: str
    valor: str = ""
    email_duvidas: str = ""
    porques: Dict[int, str] = field(default_factory=dict)
    origem_sintese: str = ORIGIN_FALLBACK


@dataclass
class SignatureConfig:
    nome: str = DEFAULT_SIGNATURE_NAME
    setor: str = DEFAULT_SIGNATURE_SECTOR
    email: str = DEFAULT_SIGNATURE_EMAIL
    horizon_url: str = DEFAULT_HORIZON_URL
    portal_url: str = DEFAULT_PORTAL_URL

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
            portal_url=_read(PORTAL_URL_ENV, DEFAULT_PORTAL_URL) or DEFAULT_PORTAL_URL,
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


# ---- utilitários de texto ------------------------------------------------------------------


def _clean_line(text: Any) -> str:
    return " ".join(str(text or "").split()).strip()


def _normalized(text: Any) -> str:
    """Minúsculas, sem acento, só letras e dígitos separados por um espaço."""
    decomposed = unicodedata.normalize("NFKD", str(text or ""))
    plain = "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in plain).split())


def count_sentences(text: str) -> int:
    clean = _clean_line(text)
    if not clean:
        return 0
    ends = len(_SENTENCE_END.findall(clean))
    return ends + (0 if _SENTENCE_END.search(clean[-1:] or " ") else 1)


def first_sentences(text: str, count: int, limit: int) -> str:
    """As `count` primeiras frases de `text`, cortadas em `limit` caracteres."""
    clean = _clean_line(text)
    taken = clean
    for index, match in enumerate(_SENTENCE_END.finditer(clean), start=1):
        if index == count:
            taken = clean[: match.end()]
            break
    if len(taken) <= limit:
        return taken
    cut = taken[: limit - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip(" ,;:-") + "…"


def extract_verified_email(source_text: str, candidate: str = "") -> str:
    """Retorna o e-mail somente se constar literalmente no texto de origem do edital."""
    haystack = (source_text or "").lower()
    cand = _clean_line(candidate).strip(".,;:()<>")
    if cand and _EMAIL_PATTERN.fullmatch(cand) and cand.lower() in haystack:
        return cand
    match = _EMAIL_PATTERN.search(source_text or "")
    return match.group(0) if match else ""


def extract_verified_value(source_text: str, candidate: str = "") -> str:
    """O valor da IA só vale se o maior número dele aparecer no texto de origem."""
    cand = _clean_line(candidate)
    numbers = _NUMBER_PATTERN.findall(cand)
    if not cand or not numbers or len(cand) > VALUE_MAX_CHARS:
        return ""
    main_number = max(numbers, key=len)
    return cand if main_number in (source_text or "") else ""


def _source_corpus(edital: dict, document_text: str = "") -> str:
    parts = [
        str(edital.get("nome") or ""),
        str(edital.get("descrição") or ""),
        str((edital.get("elegibilidade") or {}).get("requisitos_resumo") or ""),
        document_text or "",
    ]
    return "\n".join(p for p in parts if p)


# ---- evidências e validação do porquê -------------------------------------------------------


def _period(ano_inicio: Optional[int], ano_fim: Optional[int]) -> str:
    if ano_inicio and ano_fim:
        return f"{ano_inicio}–{ano_fim}" if ano_inicio != ano_fim else str(ano_inicio)
    if ano_inicio:
        return f"desde {ano_inicio}"
    return str(ano_fim) if ano_fim else ""


def evidence_lines(ind: Indicacao) -> List[str]:
    """As evidências da pessoa como são entregues à IA (projetos, artigos, áreas)."""
    lines = []
    for proj in ind.projetos_relevantes:
        details = ", ".join(x for x in (proj.papel, _period(proj.ano_inicio, proj.ano_fim)) if x)
        lines.append(f'projeto "{proj.titulo}"' + (f" ({details})" if details else ""))
    lines.extend(f'artigo "{titulo}"' for titulo in ind.artigos_relevantes)
    lines.extend(f'área "{tema}"' for tema in ind.temas_em_comum)
    return lines


def _evidence_keys(ind: Indicacao) -> List[str]:
    """Formas normalizadas que contam como citação de uma evidência."""
    keys = [_normalized(t) for t in ind.temas_em_comum]
    titles = [p.titulo for p in ind.projetos_relevantes] + list(ind.artigos_relevantes)
    for title in titles:
        words = _normalized(title).split()
        if not words:
            continue
        keys.append(" ".join(words))
        if len(words) > MIN_TITLE_WINDOW_WORDS:
            keys.extend(
                " ".join(words[i : i + MIN_TITLE_WINDOW_WORDS])
                for i in range(len(words) - MIN_TITLE_WINDOW_WORDS + 1)
            )
    return [k for k in keys if k]


def reason_problem(frase: str, ind: Indicacao) -> str:
    """
    Por que a frase da IA não vale, ou "" quando vale. Ela precisa ter de 1 a 2 frases, até 320
    caracteres, e citar uma evidência da própria pessoa: um tema inteiro, um título inteiro ou um
    trecho de 5 ou mais palavras seguidas de um título (spec 020, FR-018). Desde 18/12/2026, também:
    todo trecho entre aspas tem de estar numa evidência da pessoa sem alteração ("Baseada en ROS" no
    lugar de "Baseada em ROS" não vale), e artigo não é "coordenado".
    """
    clean = _clean_line(frase)
    if not clean or len(clean) > REASON_MAX_CHARS or count_sentences(clean) > REASON_MAX_SENTENCES:
        return REASON_NO_EVIDENCE
    haystack = f" {_normalized(clean)} "
    if not any(f" {key} " in haystack for key in _evidence_keys(ind)):
        return REASON_NO_EVIDENCE
    sources = [f" {_normalized(s)} " for s in
               [p.titulo for p in ind.projetos_relevantes] + list(ind.artigos_relevantes) + list(ind.temas_em_comum)]
    for quoted in _QUOTED_PATTERN.findall(clean):
        key = _normalized(quoted)
        if key and not any(f" {key} " in source for source in sources):
            return REASON_ALTERED_QUOTE
    if _ARTICLE_WRONG_VERB.search(clean):
        return REASON_WRONG_VERB
    return ""


def accept_reason(frase: str, ind: Indicacao) -> bool:
    """A frase da IA vale como porquê da pessoa (ver `reason_problem`)."""
    return not reason_problem(frase, ind)


# ---- compositores -----------------------------------------------------------------------------


def _subject(rec: Recomendacao) -> str:
    edital = rec.edital
    nome = _clean_line(edital.get("nome")) or "Chamada pública aberta"
    orgao = _clean_line(edital.get("orgão_fomento") or edital.get("orgao_fomento"))
    subject = f"Oportunidade {orgao}: {nome}" if orgao and orgao.lower() not in nome.lower() else f"Oportunidade: {nome}"
    return f"{HORIZON_SUBJECT_PREFIX} {subject}" if rec.is_horizon else subject


def horizon_explanation(descricao: str) -> str:
    """A explicação de contingência de uma chamada do Horizon Europe, toda em português."""
    areas = translate_areas(descricao)
    if not areas:
        return "Chamada do programa Horizon Europe, da União Europeia."
    text = f"Chamada do programa Horizon Europe, da União Europeia, nas áreas: {'; '.join(areas)}."
    return text if len(text) <= EXPLANATION_MAX_CHARS else first_sentences(text, 1, EXPLANATION_MAX_CHARS)


class DeterministicEditorialComposer:
    """Contingência offline: assunto fixo, explicação tirada da descrição, sem valor nem porquês."""

    def compose(
        self,
        rec: Recomendacao,
        campus: str,
        today: date,
        document_text: str = "",
    ) -> EditorialBrief:
        edital = rec.edital
        descricao = _clean_line(edital.get("descrição"))
        if rec.is_horizon:
            # A descrição do Horizon é a taxonomia em inglês: vira português pela tabela, e o que a tabela
            # não conhece fica de fora (ajuste de 18/12/2026).
            explicacao = horizon_explanation(descricao)
        elif descricao:
            explicacao = first_sentences(descricao, 2, EXPLANATION_MAX_CHARS)
        else:
            orgao = _clean_line(edital.get("orgão_fomento") or edital.get("orgao_fomento"))
            nome = _clean_line(edital.get("nome")) or "chamada pública"
            explicacao = f'{"O órgão " + orgao + " abriu" if orgao else "Foi aberta"} a chamada "{nome}".'
        return EditorialBrief(
            assunto=_subject(rec),
            explicacao=explicacao,
            email_duvidas=extract_verified_email(_source_corpus(edital, document_text)),
            origem_sintese=ORIGIN_FALLBACK,
        )


SYSTEM_EDITORIAL = (
    "Você escreve, em português do Brasil, o rascunho de um e-mail que a Diretoria de Pesquisa de "
    "um campus do IFES envia aos professores sobre um edital de fomento. "
    "REGRA ABSOLUTA: use APENAS fatos presentes no texto do edital e nas evidências de cada pessoa. "
    "NUNCA invente valores, datas, exigências, contatos, projetos, artigos ou áreas. "
    "Se uma informação não constar na fonte, deixe o campo vazio. "
    "Escreva TUDO em português do Brasil: traduza as áreas, os temas e os termos do programa que vierem "
    "em inglês. Só ficam no original o nome do edital e nomes próprios (Horizon Europe, ERC, EIC, EIT, MSCA)."
)


def _build_editorial_prompt(
    rec: Recomendacao, campus: str, today: date, document_text: str = ""
) -> str:
    edital = rec.edital
    pessoas = [
        {"id": index + 1, "nome": ind.professor.nome, "evidencias": evidence_lines(ind)}
        for index, ind in enumerate(rec.indicacoes)
    ]
    payload = {
        "data_referencia": today.isoformat(),
        "campus": campus,
        "edital": {
            "nome": edital.get("nome") or "",
            "orgao_fomento": edital.get("orgão_fomento") or edital.get("orgao_fomento") or "",
            "modalidade": edital.get("modalidade") or "",
            "data_encerramento": edital.get("data_encerramento") or "",
            # Horizon: as tags repetem a taxonomia em inglês; vão só as traduzidas pela tabela.
            "tags": translate_terms(edital.get("tags") or []) if rec.is_horizon else (edital.get("tags") or []),
            "elegibilidade": edital.get("elegibilidade") or {},
            # Horizon: a descrição gravada é a taxonomia em inglês; vai o resumo já em português.
            "descricao": (horizon_explanation(edital.get("descrição") or "") if rec.is_horizon
                          else (edital.get("descrição") or "")[:DESCRIPTION_PROMPT_CHARS]),
        },
        "texto_documento_principal": (document_text or "")[:DOCUMENT_PROMPT_CHARS],
        "pessoas": pessoas,
    }
    if rec.is_horizon:
        # As áreas já traduzidas pela tabela: a IA usa estes nomes em vez dos originais em inglês.
        payload["edital"]["areas_em_portugues"] = translate_areas(edital.get("descrição") or "")
    return (
        "Gere APENAS um objeto JSON válido (sem markdown) com as chaves:\n"
        "{\n"
        '  "explicacao": "2 a 3 frases simples: o que o edital financia e para quem ele serve",\n'
        '  "valor": "valor global ou por proposta, copiado do texto (ex.: R$ 2.500.000,00), ou vazio",\n'
        '  "email_duvidas": "e-mail oficial de dúvidas APENAS se aparecer literalmente no texto, senão vazio",\n'
        '  "porques": [{"id": 1, "frase": "1 a 2 frases dizendo por que a pessoa combina com o edital"}]\n'
        "}\n"
        "Cada frase de porquê DEVE citar literalmente pelo menos uma das evidências daquela pessoa "
        "(o título do projeto ou do artigo, ou o nome da área, entre aspas como foi dado) e ligá-la "
        "ao tema do edital. Escreva na terceira pessoa, sem repetir o nome (ex.: 'Coordena o projeto "
        "\"...\", ligado à linha X do edital.'), nunca 'você'. Não cite nada que não esteja nas "
        "evidências nem atribua papel diferente do informado. Copie os títulos entre aspas exatamente como "
        "foram dados, sem trocar nenhuma letra. Para projeto, use o papel informado (coordena, participa); "
        "para artigo, use 'publicou' ou 'é autor de', nunca 'coordena o artigo'.\n"
        "Tudo em português do Brasil: use os nomes de 'areas_em_portugues' quando existirem e nunca copie "
        "áreas ou termos em inglês (o nome do edital fica como está).\n\n"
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


def _accepted_reasons(data: Dict[str, Any], rec: Recomendacao) -> Dict[int, str]:
    reasons: Dict[int, str] = {}
    for item in data.get("porques") or []:
        if not isinstance(item, dict):
            continue
        try:
            index = int(item.get("id")) - 1
        except (TypeError, ValueError):
            continue
        frase = _clean_line(item.get("frase"))
        if frase and english_terms(frase):
            logger.info("Porquê da IA recusado (termos do Horizon em inglês): id %s.", item.get("id"))
            continue
        problem = reason_problem(frase, rec.indicacoes[index]) if 0 <= index < len(rec.indicacoes) else REASON_NO_EVIDENCE
        if not problem:
            reasons[index] = frase
        elif frase:
            logger.info("Porquê da IA recusado (%s): id %s.", problem, item.get("id"))
    return reasons


def _sanitize_brief(
    data: Dict[str, Any],
    rec: Recomendacao,
    fallback: EditorialBrief,
    source_text: str,
) -> EditorialBrief:
    explicacao = _clean_line(data.get("explicacao"))
    if (
        not explicacao
        or len(explicacao) > EXPLANATION_MAX_CHARS
        or count_sentences(explicacao) > EXPLANATION_MAX_SENTENCES
    ):
        explicacao = fallback.explicacao
    elif english_terms(explicacao):
        logger.info(
            "Explicação da IA recusada (termos do Horizon em inglês: %s): usando a contingência.",
            ", ".join(english_terms(explicacao)),
        )
        explicacao = fallback.explicacao
    return EditorialBrief(
        assunto=fallback.assunto,
        explicacao=explicacao,
        valor=extract_verified_value(source_text, data.get("valor")),
        email_duvidas=extract_verified_email(source_text, _clean_line(data.get("email_duvidas"))),
        porques=_accepted_reasons(data, rec),
        origem_sintese=ORIGIN_AI,
    )


class LLMEditorialComposer:
    """
    Um pedido por edital à IA, com validação factual e delegação automática para a
    contingência quando falta chave ou há erro de rede, de cota ou JSON inválido.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        fallback: Optional[IEditorialComposer] = None,
        llm_call=None,
        sleep=time.sleep,
    ):
        self.api_key = api_key if api_key is not None else (os.getenv("GEMINI_API_KEY") or "").strip()
        self.model = model or (os.getenv("GEMINI_MODEL") or DEFAULT_GEMINI_EDITORIAL_MODEL).strip()
        self.fallback = fallback or DeterministicEditorialComposer()
        self._llm_call = llm_call
        self._sleep = sleep

    def _call_with_retry(self, prompt: str) -> str:
        for attempt in range(TRANSIENT_RETRIES + 1):
            try:
                return self._call_provider(prompt)
            except Exception as exc:  # noqa: BLE001 - só o erro passageiro é repetido
                if attempt == TRANSIENT_RETRIES or not _is_transient(exc):
                    raise
                logger.info("IA sobrecarregada (%s); nova tentativa em %.0f s.", type(exc).__name__,
                            TRANSIENT_WAIT_S * (attempt + 1))
                self._sleep(TRANSIENT_WAIT_S * (attempt + 1))
        raise RuntimeError("inalcançável")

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
            raw = self._call_with_retry(_build_editorial_prompt(rec, campus, today, document_text))
            parsed = _parse_json_object(raw)
            return _sanitize_brief(parsed, rec, fallback_brief, _source_corpus(rec.edital, document_text))
        except Exception as exc:  # noqa: BLE001 - qualquer falha ativa a contingência, com log
            logger.warning(
                "Explicação e porquês por IA indisponíveis para %s (%s): usando a contingência.",
                rec.edital.get("nome") or rec.edital.get("link"),
                type(exc).__name__,
            )
            return fallback_brief
