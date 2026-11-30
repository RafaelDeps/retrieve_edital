"""
Recomendação semanal de editais a professores no Telegram (spec 012 / feature 001).

Roteiro: professores e grupos do Horizon → editais abertos ainda não recomendados →
vetores (com cache) → quem recomendar (docentes + grupos) → enriquecimento sob
demanda do PDF principal quando necessário → composição editorial (IA ou
contingência determinística) → envio ao grupo por unidade editorial → índice de
enviados atualizado atomicamente por edital. Sem credenciais do Telegram, só mostra
a prévia no log.

Uso: `python -m src.flows.recommend_flow`. Código de saída 1 quando nada pôde ser
enviado ou houve falha no Telegram; 0 no resto.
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
from src.recommendation.message import build_delivery_units
from src.recommendation.sent_store import FILENAME as SENT_FILENAME
from src.recommendation.sent_store import SentStore
from src.recommendation.telegram_client import TelegramClient, TelegramError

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


def _unpack_profiles(loaded: tuple) -> Tuple[list, list, str]:
    if len(loaded) == 3:
        return loaded[0], loaded[1], loaded[2]
    return loaded[0], [], loaded[1]


def _compose_batch(
    recs: List[Recomendacao],
    campus: str,
    today: date,
    composer: IEditorialComposer,
    document_fetcher: Callable[[dict], str],
) -> List[Tuple[Recomendacao, EditorialBrief]]:
    composed: List[Tuple[Recomendacao, EditorialBrief]] = []
    for rec in recs:
        doc_text = document_fetcher(rec.edital)
        brief = composer.compose(rec, campus, today, document_text=doc_text)
        composed.append((rec, brief))
    return composed


def run(
    today: Optional[date] = None,
    profiles_loader: Optional[Callable] = None,
    embedder: Optional[IEmbeddingService] = None,
    telegram: Optional[TelegramClient] = None,
    output_dir: str = "data/output",
    registry_dir: str = "registry",
    composer: Optional[IEditorialComposer] = None,
    document_fetcher: Optional[Callable[[dict], str]] = None,
    signature: Optional[SignatureConfig] = None,
) -> int:
    today = today or date.today()
    campus = horizon_profiles.campus_name()
    loader = profiles_loader or (lambda: horizon_profiles.load_profiles(registry_dir, today, campus=campus))
    professors, groups, origin = _unpack_profiles(loader())
    if not professors and not groups:
        logger.error("Sem professores (Horizon indisponível e sem cópia anterior): nada enviado.")
        _write_summary(["❌ Horizon ETL indisponível e sem cópia anterior: nada enviado."])
        return 1
    with_lattes = sum(1 for p in professors if p.tem_lattes)
    logger.info(
        "Horizon carregado: %s professores (%s com Lattes), %s grupos, origem %s.",
        len(professors),
        with_lattes,
        len(groups),
        origin,
    )

    editais = load_open_editais(output_dir)
    sent = SentStore(os.path.join(registry_dir, SENT_FILENAME))
    new_editais = [e for e in editais if not sent.was_sent(e.get("link"))]

    cache = EmbeddingCache(os.path.join(registry_dir, CACHE_FILENAME))
    texts = [p.texto for p in professors] + [g.texto for g in groups] + [edital_text(e) for e in editais]
    vectors, pending = cache.vectors_for(texts, embedder or GeminiEmbeddingService(), today)
    cache.prune(today)

    recs = recommend(new_editais, professors, vectors, today, reference=editais, groups=groups)
    main_recs = sorted((r for r in recs if not r.is_horizon), key=lambda r: r.edital.get("data_encerramento") or "9999")
    max_horizon = int(_env_number(MAX_HORIZON_ENV, DEFAULT_MAX_HORIZON, int))
    horizon_recs = sorted((r for r in recs if r.is_horizon), key=lambda r: -r.best_score)[:max_horizon]
    reminder_days = int(_env_number(REMINDER_DAYS_ENV, DEFAULT_REMINDER_DAYS, int))
    reminder = sent.reminder(editais, today, reminder_days)

    active_composer = composer or LLMEditorialComposer()
    fetcher = document_fetcher or fetch_main_document_text
    main_composed = _compose_batch(main_recs, campus, today, active_composer, fetcher)
    horizon_composed = _compose_batch(horizon_recs, campus, today, active_composer, fetcher)

    all_briefs = [b for _, b in main_composed + horizon_composed]
    ai_count = sum(1 for b in all_briefs if b.origem_sintese == ORIGIN_AI)
    fallback_count = len(all_briefs) - ai_count

    units = build_delivery_units(
        main_composed,
        horizon_composed,
        reminder,
        today,
        campus,
        reminder_days=reminder_days,
        signature=signature,
    )
    total_parts = sum(len(u.parts) for u in units)

    new_texts = {edital_text(e) for e in new_editais}
    pending_editais = len([t for t in pending if t in new_texts])
    summary = [
        f"Professores: {len(professors)} ({with_lattes} com Lattes), grupos: {len(groups)}, origem {origin}",
        f"Editais recomendados: {len(main_recs)} (+{len(horizon_recs)} do Horizon)",
        f"Síntese editorial: {ai_count} via IA, {fallback_count} via contingência",
        f"Vetores novos: {cache.new_count}",
        f"Pendentes por cota da IA: {len(pending)} textos ({pending_editais} editais)",
        f"Mensagens/partes: {total_parts}",
    ]

    telegram = telegram or TelegramClient()
    if not telegram.can_send:
        part_idx = 0
        for unit in units:
            for part in unit.parts:
                part_idx += 1
                logger.info("Prévia, parte %s/%s:\n%s", part_idx, total_parts, part)
        logger.info("Modo prévia: nada enviado (sem TELEGRAM_BOT_TOKEN/TELEGRAM_CHAT_ID).")
        cache.save()
        _write_summary(summary + ["Modo prévia: nada enviado."])
        return 0

    sent_parts = 0
    sent_editais = 0
    try:
        for unit in units:
            for part in unit.parts:
                telegram.send(part)
                sent_parts += 1
            if unit.kind == "edital" and unit.edital_link:
                sent.mark_sent([(unit.edital_link, unit.edital_nome or "")], today)
                sent_editais += 1
    except TelegramError as exc:
        logger.error(
            "Telegram recusou o envio (%s) após %s parte(s) e %s edital(is) confirmado(s).",
            exc,
            sent_parts,
            sent_editais,
        )
        cache.save()
        _write_summary(summary + [f"❌ Falha no envio ao Telegram: {exc}"])
        return 1

    cache.save()
    logger.info("Enviadas %s parte(s) ao grupo (%s editais marcados).", sent_parts, sent_editais)
    _write_summary(summary + [f"✅ Enviadas {sent_parts} parte(s) ao grupo."])
    return 0


if __name__ == "__main__":
    load_dotenv(".env")
    logging.basicConfig(level=logging.INFO)
    sys.exit(run())
