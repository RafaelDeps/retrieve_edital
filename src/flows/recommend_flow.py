"""
Recomendação semanal de editais a pessoas do campus, no Slack (spec 012, revista na spec 020).

Roteiro:
1. Pessoas do campus com Lattes, vindas do Horizon (as sem Lattes vão para o resumo).
2. Editais abertos ainda não recomendados.
3. Vetores, com cache.
4. Quem recomendar, só pessoas e pelas evidências delas.
5. Texto do documento principal, quando necessário.
6. Explicação e porquês: um pedido à IA por edital, com contingência.
7. Uma mensagem por edital no Slack.
8. Índice de enviados atualizado por edital, só quando todas as partes foram aceitas.

Sem webhook, ou fora da `main`, o fluxo só mostra a prévia no log.

Uso: `python -m src.flows.recommend_flow`. O código de saída é 1 só quando o Horizon
está indisponível e não há cópia anterior. Uma falha do Slack é avisada
(`::warning::` e resumo) e termina com 0, como no horizon_etl.
"""

import json
import logging
import os
import sys
from datetime import date
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from dotenv import load_dotenv

from src.recommendation import horizon_profiles
from src.recommendation.edital_enricher import fetch_main_document_text
from src.recommendation.editorial import (
    ORIGIN_AI,
    EditorialBrief,
    IEditorialComposer,
    LLMEditorialComposer,
    SignatureConfig,
)
from src.recommendation.embeddings import CACHE_FILENAME, EmbeddingCache, GeminiEmbeddingService, IEmbeddingService
from src.recommendation.matcher import Recomendacao, _env_number, edital_text, recommend
from src.recommendation.message import KIND_REMINDER, build_delivery_units
from src.recommendation.sent_store import FILENAME as SENT_FILENAME
from src.recommendation.sent_store import SentStore
from src.recommendation.slack_client import SlackClient, SlackError

logger = logging.getLogger(__name__)

MAX_HORIZON_ENV = "RECOMENDACAO_MAX_HORIZON"
REMINDER_DAYS_ENV = "RECOMENDACAO_LEMBRETE_DIAS"
DEFAULT_MAX_HORIZON = 5
DEFAULT_REMINDER_DAYS = 7
SUMMARY_ENV = "GITHUB_STEP_SUMMARY"


def load_open_editais(output_dir: str) -> List[dict]:
    editais = []
    for path in sorted(Path(output_dir).glob("*.json")):
        try:
            edital = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(edital, dict) and (edital.get("status") or "") == "aberto" and edital.get("link"):
            editais.append(edital)
    return editais


def _write_summary(lines: List[str]) -> None:
    path = os.getenv(SUMMARY_ENV)
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write("### Recomendação semanal\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")


def _compose_batch(
    recs: List[Recomendacao],
    campus: str,
    today: date,
    composer: IEditorialComposer,
    document_fetcher: Callable[[dict], str],
) -> List[Tuple[Recomendacao, EditorialBrief]]:
    composed: List[Tuple[Recomendacao, EditorialBrief]] = []
    for rec in recs:
        brief = composer.compose(rec, campus, today, document_text=document_fetcher(rec.edital))
        for index, frase in brief.porques.items():
            if 0 <= index < len(rec.indicacoes):
                rec.indicacoes[index].porque = frase
        composed.append((rec, brief))
    return composed


def _ignored_line(ignored: List[str]) -> str:
    return f"Ignorados sem Lattes: {len(ignored)}" + (f" ({', '.join(ignored)})" if ignored else "")


def run(
    today: Optional[date] = None,
    profiles_loader: Optional[Callable] = None,
    embedder: Optional[IEmbeddingService] = None,
    slack: Optional[SlackClient] = None,
    output_dir: str = "data/output",
    registry_dir: str = "registry",
    composer: Optional[IEditorialComposer] = None,
    document_fetcher: Optional[Callable[[dict], str]] = None,
    signature: Optional[SignatureConfig] = None,
) -> int:
    today = today or date.today()
    campus = horizon_profiles.campus_name()
    loader = profiles_loader or (lambda: horizon_profiles.load_profiles(registry_dir, today, campus=campus))
    professors, ignored, origin = loader()
    if not professors:
        logger.error("Sem pessoas (Horizon indisponível e sem cópia anterior): nada enviado.")
        _write_summary(["❌ Horizon ETL indisponível e sem cópia anterior: nada enviado."])
        return 1
    logger.info("Horizon carregado: %s pessoas com Lattes, origem %s.", len(professors), origin)
    if ignored:
        logger.info("%s.", _ignored_line(ignored))

    editais = load_open_editais(output_dir)
    sent = SentStore(os.path.join(registry_dir, SENT_FILENAME))
    new_editais = [e for e in editais if not sent.was_sent(e.get("link"))]

    cache = EmbeddingCache(os.path.join(registry_dir, CACHE_FILENAME))
    texts = [p.texto for p in professors] + [edital_text(e) for e in editais]
    vectors, pending = cache.vectors_for(texts, embedder or GeminiEmbeddingService(), today)
    cache.prune(today)

    recs = recommend(new_editais, professors, vectors, today, reference=editais)
    main_recs = sorted((r for r in recs if not r.is_horizon), key=lambda r: r.edital.get("data_encerramento") or "9999")
    max_horizon = int(_env_number(MAX_HORIZON_ENV, DEFAULT_MAX_HORIZON, int))
    horizon_recs = sorted((r for r in recs if r.is_horizon), key=lambda r: -r.best_score)[:max_horizon]
    reminder_days = int(_env_number(REMINDER_DAYS_ENV, DEFAULT_REMINDER_DAYS, int))
    reminder = sent.reminder(editais, today, reminder_days)

    active_composer = composer or LLMEditorialComposer()
    fetcher = document_fetcher or fetch_main_document_text
    composed = _compose_batch(main_recs + horizon_recs, campus, today, active_composer, fetcher)
    main_composed, horizon_composed = composed[: len(main_recs)], composed[len(main_recs) :]

    briefs = [b for _, b in composed]
    ai_explanations = sum(1 for b in briefs if b.origem_sintese == ORIGIN_AI)
    people = [ind for rec, _ in composed for ind in rec.indicacoes]
    ai_reasons = sum(1 for ind in people if ind.porque)

    units = build_delivery_units(
        main_composed, horizon_composed, reminder, today, campus,
        reminder_days=reminder_days, signature=signature,
    )
    total_parts = sum(len(u.parts) for u in units)

    new_texts = {edital_text(e) for e in new_editais}
    pending_editais = len([t for t in pending if t in new_texts])
    summary = [
        f"Pessoas: {len(professors)} com Lattes, origem {origin}",
        _ignored_line(ignored),
        f"Editais recomendados: {len(main_recs)} (+{len(horizon_recs)} do Horizon)",
        f"Explicação: {ai_explanations} via IA, {len(briefs) - ai_explanations} via contingência",
        f"Porquês: {ai_reasons} via IA, {len(people) - ai_reasons} por evidências",
        f"Vetores novos: {cache.new_count}",
        f"Pendentes por cota da IA: {len(pending)} textos ({pending_editais} editais)",
        f"Mensagens/partes: {len(units)}/{total_parts}",
    ]
    if not units:
        summary.append("Sem editais novos nesta semana: nada a enviar.")

    slack = slack or SlackClient()
    skip = slack.skip_reason
    if skip:
        print(skip)
        part_idx = 0
        for unit in units:
            for part in unit.parts:
                part_idx += 1
                logger.info("Prévia, parte %s/%s:\n%s", part_idx, total_parts, part)
        logger.info("Modo prévia: nada enviado.")
        cache.save()
        _write_summary(summary + [f"Modo prévia: nada enviado ({skip.split('::')[-1]})"])
        return 0

    sent_parts = 0
    sent_editais = 0
    try:
        for unit in units:
            for part in unit.parts:
                slack.send(part)
                sent_parts += 1
            if unit.kind != KIND_REMINDER and unit.edital_link:
                sent.mark_sent([(unit.edital_link, unit.edital_nome or "")], today)
                sent_editais += 1
    except SlackError as exc:
        print(exc.warning)
        logger.error(
            "Slack recusou o envio (%s) após %s parte(s) e %s edital(is) confirmado(s).",
            exc, sent_parts, sent_editais,
        )
        cache.save()
        _write_summary(summary + [
            f"❌ Envio ao Slack interrompido ({exc}): {sent_editais} edital(is) enviado(s); o resto volta na próxima semana."
        ])
        return 0

    cache.save()
    logger.info("Enviadas %s parte(s) ao Slack (%s editais marcados).", sent_parts, sent_editais)
    _write_summary(summary + [f"✅ Enviadas {sent_parts} parte(s) ao Slack."])
    return 0


if __name__ == "__main__":
    load_dotenv(".env")
    logging.basicConfig(level=logging.INFO)
    sys.exit(run())
