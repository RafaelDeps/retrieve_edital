"""
Roteiro comum dos fluxos ETL e registro de erros de transformação (issue #10, spec 007).

Os fluxos FAPES, FINEP, CONIF, PRPPG/IFES, PROEX/IFES, CAPES e CNPq tinham o mesmo
corpo copiado: ler a fonte, transformar em paralelo, emitir estatísticas,
registrar recusas, gravar e indexar. Cada correção precisava ser repetida em
sete arquivos. Agora cada fluxo só declara o que é dele (`FlowSpec` e como montar
a fonte) e chama `run_standard_pipeline`. O Horizon, com roteiro próprio desde a
spec 005, usa só `transform_all`.

Um item cuja transformação lança erro deixava apenas uma linha no log da execução:
não entrava em índice nenhum, era baixado e lido de novo em toda execução e o
fluxo aparecia como Sucesso. Agora ele vai para o índice de recusados com
validade curta (padrão 3 dias), entra na contagem `errors=` e o runner marca
Atenção.
"""

import logging
import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

from src import continuous_flow_store, rejection_store
from src.core.interfaces import ISink, ISource, ITransform
from src.domain.models import EditalDomain, RawEdital
from src.flow_health import emit_flow_stats, network_stats
from src.processed_store import DEFAULT_PATH, add_many, get_keys_set

logger = logging.getLogger(__name__)

TRANSFORM_MAX_WORKERS = 2  # conservador por causa dos limites do provedor de IA
TRANSFORM_ERROR_TTL_ENV = "TRANSFORM_ERROR_TTL_DAYS"
DEFAULT_TRANSFORM_ERROR_TTL_DAYS = 3
TRANSFORM_ERROR_REASON = "erro na transformação: {error_type}"


@dataclass(frozen=True)
class TransformError:
    url: str
    title: str
    error_type: str
    message: str


@dataclass
class TransformOutcome:
    valid: List[EditalDomain] = field(default_factory=list)
    errors: List[TransformError] = field(default_factory=list)


def transform_all(
    transform: ITransform, raw_items: List[RawEdital], max_workers: int = TRANSFORM_MAX_WORKERS
) -> TransformOutcome:
    """Transforma o lote em paralelo; devolve os válidos (na ordem do lote) e os erros."""
    from src.components.transforms.extraction_service import AIUnavailableError

    outcome = TransformOutcome()
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = [(executor.submit(transform.process, item), item) for item in raw_items]
        for future, raw_item in futures:
            try:
                domain = future.result()
            except AIUnavailableError as exc:
                # O normalizador converte isso em adiamento (spec 004); se chegar
                # aqui, não é erro do item.
                logger.warning("Item adiado (IA indisponível: %s): %s", exc.reason, raw_item.title)
                continue
            except Exception as exc:
                logger.error("Failed to transform item %s: %s", raw_item.title, exc)
                outcome.errors.append(
                    TransformError(
                        url=(raw_item.url or "").strip(),
                        title=raw_item.title or "",
                        error_type=type(exc).__name__,
                        message=str(exc),
                    )
                )
                continue
            if domain:
                outcome.valid.append(domain)
    return outcome


def transform_error_ttl_days() -> int:
    raw = os.getenv(TRANSFORM_ERROR_TTL_ENV)
    if raw is None or not raw.strip():
        return DEFAULT_TRANSFORM_ERROR_TTL_DAYS
    try:
        value = int(raw)
    except ValueError:
        value = -1
    if value < 0:
        logger.warning(
            "%s inválido (%r); usando o padrão %s.",
            TRANSFORM_ERROR_TTL_ENV, raw, DEFAULT_TRANSFORM_ERROR_TTL_DAYS,
        )
        return DEFAULT_TRANSFORM_ERROR_TTL_DAYS
    return value


CLOSED_REASON_PREFIX = "prazo encerrado"


def retire_refused(sink, rejections: Dict[str, str]) -> None:
    """
    Arquivo antigo de um item que a releitura recusou (spec 010): documento de
    apoio sai do acervo; prazo encerrado fica, marcado como encerrado.
    """
    retire = getattr(sink, "retire_links", None)
    if not rejections or retire is None:
        return
    from src.components.transforms.extraction_prompts import SUPPORTING_DOCUMENT_REASON
    from src.components.transforms.publication_rules import REASON_NO_OFFICIAL_DOCUMENT

    # Spec 023: o card publicado como fluxo contínuo só por texto não oficial sai; volta com o documento oficial.
    remove = {
        link for link, reason in rejections.items()
        if reason in (SUPPORTING_DOCUMENT_REASON, REASON_NO_OFFICIAL_DOCUMENT)
    }
    close = {link for link, reason in rejections.items() if reason.startswith(CLOSED_REASON_PREFIX)}
    removed, closed = retire(remove, close)
    if removed or closed:
        logger.info("Releitura: %s arquivo(s) de apoio removido(s), %s encerrado(s).", removed, closed)


def record_continuous_flow(transform, persisted_items, processed_index_path: str) -> int:
    """
    Guarda a origem do fluxo contínuo dos links gravados (spec 010); o link
    gravado sem fluxo contínuo sai do índice (ganhou prazo).
    """
    origins = getattr(transform, "continuous_flow", None)
    if origins is None:
        return 0
    links = [(item.link or "").strip() for item in persisted_items]
    entries = {link: origins[link] for link in links if link in origins}
    cleared = [link for link in links if link and link not in origins]
    return continuous_flow_store.record(
        entries, cleared, path=continuous_flow_store.path_next_to(processed_index_path)
    )


def record_transform_errors(fonte_key: str, errors: List[TransformError]) -> int:
    """Registra os erros com URL no índice de recusados, com validade curta."""
    entries = {
        error.url: TRANSFORM_ERROR_REASON.format(error_type=error.error_type)
        for error in errors
        if error.url
    }
    if not entries:
        return 0
    return rejection_store.record(fonte_key, entries, ttl_days=transform_error_ttl_days())


def visual_reads_of(transform: ITransform) -> int:
    """Documentos lidos como imagem pela IA do normalizador (spec 013); 0 sem o dado."""
    count = getattr(getattr(transform, "extraction_service", None), "visual_reads", 0)
    return count if isinstance(count, int) else 0


def error_stats(errors: List[TransformError]) -> dict:
    """Campos `errors`/`error_types` para `emit_flow_stats`; vazio sem erros."""
    if not errors:
        return {}
    counts = Counter(error.error_type for error in errors)
    ordered = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    return {
        "errors": len(errors),
        "error_types": ",".join(f"{name}:{count}" for name, count in ordered),
    }


def links_of(persisted: Iterable[EditalDomain]) -> List[str]:
    return [domain.link for domain in persisted]


@dataclass
class PipelineResult:
    """O que uma execução do roteiro comum produziu (usado por quem responde depois)."""

    persisted: Dict[str, str] = field(default_factory=dict)  # link -> nome
    # link -> orgão_fomento dos gravados: a promoção a fonte da comunidade
    # (spec 015) usa o órgão lido do edital como nome da instituição.
    agencies: Dict[str, str] = field(default_factory=dict)
    rejections: Dict[str, str] = field(default_factory=dict)  # link -> motivo
    errors: List[TransformError] = field(default_factory=list)
    deferred: List[str] = field(default_factory=list)
    # Checagem contra o acervo (spec 017), só nos fluxos da comunidade.
    duplicates: Dict[str, Tuple[str, str]] = field(default_factory=dict)  # link -> (fonte, link original)
    joined: Dict[str, str] = field(default_factory=dict)  # link -> nome do edital original
    pending: List[str] = field(default_factory=list)


def record_source_rejections(fonte_key: str, source) -> Dict[str, str]:
    """
    Recusas feitas pela própria fonte, antes da transformação (ex.: o filtro de
    tema das indicações, spec 009). `rejections_short` usa a validade curta dos
    erros (ex.: link inacessível, que pode voltar logo).
    """
    normal = dict(getattr(source, "rejections", None) or {})
    short = dict(getattr(source, "rejections_short", None) or {})
    if normal:
        rejection_store.record(fonte_key, normal)
    if short:
        rejection_store.record(fonte_key, short, ttl_days=transform_error_ttl_days())
    return {**normal, **short}


@dataclass(frozen=True)
class FlowSpec:
    """O que diferencia um fluxo comum: a chave da fonte, o rótulo e as chaves do índice."""

    fonte_key: str
    label: str
    processed_keys: Callable[[Iterable[EditalDomain]], List[str]] = links_of
    # Validade, em dias, das recusas "prazo encerrado" deste fluxo (spec 015).
    # None = padrão do rejection_store. As fontes da comunidade usam um ano: a
    # primeira leitura de uma lista traz dezenas de editais antigos, que não
    # devem voltar à IA toda semana.
    closed_rejection_ttl_days: Optional[int] = None
    # Spec 017: compara os editais lidos com o acervo antes de gravar (duplicatas e
    # alterações). Só os fluxos da comunidade ligam.
    check_collection: bool = False


def record_transform_rejections(spec: FlowSpec, rejections: Dict[str, str]) -> None:
    """
    Recusas do Transform; "prazo encerrado" com a validade do fluxo, quando houver, e "sem documento
    oficial" (spec 023) com a validade curta dos erros de leitura: o documento pode aparecer logo.
    """
    from src.components.transforms.publication_rules import REASON_NO_OFFICIAL_DOCUMENT

    unofficial = {k: v for k, v in rejections.items() if v == REASON_NO_OFFICIAL_DOCUMENT}
    rest = {k: v for k, v in rejections.items() if k not in unofficial}
    if unofficial:
        rejection_store.record(spec.fonte_key, unofficial, ttl_days=transform_error_ttl_days())
    ttl = spec.closed_rejection_ttl_days
    if ttl is None:
        rejection_store.record(spec.fonte_key, rest)
        return
    closed = {k: v for k, v in rest.items() if v.startswith(CLOSED_REASON_PREFIX)}
    others = {k: v for k, v in rest.items() if k not in closed}
    rejection_store.record(spec.fonte_key, others)
    rejection_store.record(spec.fonte_key, closed, ttl_days=ttl)


def _sink_dirs(sink) -> Tuple[str, str]:
    from src.components.transforms import collection_index

    return (
        getattr(sink, "output_dir", None) or collection_index.DEFAULT_OUTPUT_DIR,
        getattr(sink, "archive_dir", None) or collection_index.DEFAULT_ARCHIVE_DIR,
    )


def apply_updates(sink, updates) -> int:
    """Grava as atualizações decididas fora do sink (spec 017)."""
    update = getattr(sink, "update_existing", None)
    if not updates:
        return 0
    if update is None:
        logger.warning("Sink sem update_existing: %s atualização(ões) da comunidade pulada(s).", len(updates))
        return 0
    return sum(1 for path, data in updates if update(path, data))


def _saved_files(fonte_key: str, sink):
    import json
    from pathlib import Path

    from src.components.transforms.source_identity import SavedFile

    output_dir, archive_dir = _sink_dirs(sink)
    found = []
    for directory, archived in ((output_dir, False), (archive_dir, True)):
        base = Path(directory)
        if not base.is_dir():
            continue
        for path in sorted(base.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.warning("Limpeza (spec 019): arquivo ilegível ignorado: %s (%s)", path.name, exc)
                continue
            if isinstance(data, dict) and data.get("fonte_key") == fonte_key:
                found.append(SavedFile(str(path), data, archived))
    return found


def cleanup_source(fonte_key: str, sink) -> int:
    """
    Spec 019: o mesmo edital em dois arquivos vira um; tópico do Horizon
    cancelado deixa de estar aberto. Roda antes da leitura e depois da gravação;
    sem nada a corrigir, não muda nada. Falha num caso só vai para o log.
    """
    from pathlib import Path

    from src.components.transforms.source_identity import ACTION_CLOSE, RULES_BY_SOURCE, plan_cleanup

    if fonte_key not in RULES_BY_SOURCE or getattr(sink, "output_dir", None) is None:
        return 0
    try:
        corrections = plan_cleanup(_saved_files(fonte_key, sink), fonte_key)
    except Exception as exc:
        logger.error("Limpeza (spec 019) não planejada para %s (%s): %s", fonte_key, type(exc).__name__, exc)
        return 0
    done = 0
    for correction in corrections:
        try:
            if correction.acao == ACTION_CLOSE:
                if sink.mark_closed(correction.caminho):
                    logger.warning("Limpeza (spec 019, %s): encerrado %s", correction.regra, Path(correction.caminho).name)
                    done += 1
                continue
            keeper = correction.mantido
            kept_path = keeper.caminho
            to_remove = [item.caminho for item in correction.removidos]
            if correction.regravar_em and correction.regravar_em != keeper.caminho:
                if not sink.update_existing(correction.regravar_em, keeper.dados):
                    continue
                to_remove = [path for path in to_remove if path != correction.regravar_em] + [keeper.caminho]
                kept_path = correction.regravar_em
            sink.remove_files(to_remove)
            logger.warning(
                "Limpeza (spec 019, %s): mantido %s, removido %s",
                correction.regra, Path(kept_path).name, ", ".join(Path(p).name for p in to_remove if p != kept_path),
            )
            done += 1
        except Exception as exc:
            logger.error("Limpeza (spec 019) falhou em %s: %s", correction.caminho or getattr(correction.mantido, "caminho", ""), exc)
    return done


def make_guard(sink, processed_index_path: str, today: Optional[date] = None):
    from src import community_complements_store
    from src.components.transforms.collection_guard import CollectionGuard

    output_dir, archive_dir = _sink_dirs(sink)
    return CollectionGuard(
        output_dir=output_dir,
        archive_dir=archive_dir,
        store_path=community_complements_store.path_next_to(processed_index_path),
        today=today,
    )


def reapply_after_write(sink, links: Iterable[str], processed_index_path: str, today: Optional[date] = None) -> int:
    """
    Depois de gravar: aplica de novo o que a comunidade juntou aos editais que a
    fonte acabou de regravar (spec 017, FR-024). Falha aqui só vai para o log.
    """
    from src import community_complements_store
    from src.components.transforms.collection_guard import reapply_complements

    output_dir, archive_dir = _sink_dirs(sink)
    try:
        updates = reapply_complements(
            links,
            output_dir=output_dir,
            archive_dir=archive_dir,
            store_path=community_complements_store.path_next_to(processed_index_path),
            today=today,
        )
    except Exception as exc:
        logger.error("Complementos da comunidade não reaplicados (%s): %s", type(exc).__name__, exc)
        return 0
    return apply_updates(sink, updates)


def run_standard_pipeline(
    spec: FlowSpec,
    make_source: Callable[[Set[str]], ISource[RawEdital]],
    source: Optional[ISource[RawEdital]] = None,
    transform: Optional[ITransform[RawEdital, EditalDomain]] = None,
    sink: Optional[ISink[EditalDomain]] = None,
    processed_index_path: str = DEFAULT_PATH,
    extra_stats: Optional[Callable[[Any], Dict[str, Any]]] = None,
    today: Optional[date] = None,
) -> PipelineResult:
    """
    Ler → transformar → estatísticas → recusas e erros → gravar → indexar.

    `extra_stats(source)` (opcional) devolve campos a mais para a linha
    `[flow-stats]`; é chamado uma vez, logo depois da leitura (spec 015).
    """
    from src.components.sinks.json_sink import LocalJSONSink
    from src.components.transforms.edital_normalizer import EditalNormalizer

    # Recusas (e erros) ainda válidas contam como já vistas: sem isso, um item
    # recusado volta como novo em toda execução, com PDF baixado e IA de novo.
    seen = get_keys_set(spec.fonte_key, path=processed_index_path)
    seen = seen | rejection_store.get_active_keys(spec.fonte_key)
    transform = transform or EditalNormalizer()
    sink = sink or LocalJSONSink()
    cleaned = cleanup_source(spec.fonte_key, sink)
    guard = None
    swept = None
    if spec.check_collection and getattr(sink, "output_dir", None) is None:
        # Sink sem pasta de acervo (só nos testes): não há acervo para comparar.
        logger.info("Checagem contra o acervo pulada: sink sem pasta de saída.")
    elif spec.check_collection:
        if hasattr(transform, "keep_amendments"):
            # A alteração marcada pela fonte segue para a checagem em vez de ser
            # recusada como documento de apoio.
            transform.keep_amendments = True
        # Spec 017: alterações pendentes cujo original já chegou entram agora, sem
        # IA; duplicatas e pendentes não são lidas de novo.
        guard = make_guard(sink, processed_index_path, today)
        swept = guard.sweep_pending()
        apply_updates(sink, swept.updates)
        seen = seen | guard.resolved_links()
    source = source or make_source(seen)

    logger.info("Starting %s Pipeline...", spec.label)
    logger.info("Phase 1: Extraction")
    raw_data_list = source.read()

    # Quantos itens a origem devolveu antes da deduplicação: é o que permite ao
    # runner separar "portal sem novidade" de "source quebrado".
    listing_count = getattr(source, "last_listing_count", len(raw_data_list))
    extra = dict(extra_stats(source) or {}) if extra_stats else {}
    if cleaned:
        extra["cleanup"] = cleaned
    if swept is not None and swept.joined:
        extra["joined"] = len(swept.joined)

    if not raw_data_list:
        emit_flow_stats(raw_count=listing_count, new_count=0, **network_stats(source), **extra)
        result = PipelineResult(rejections=record_source_rejections(spec.fonte_key, source))
        logger.warning("Extraction returned empty. Halting pipeline.")
        return result

    logger.info("Extracted %s raw records.", len(raw_data_list))
    logger.info("Phase 2: Transformation (Parallel)")
    outcome = transform_all(transform, raw_data_list)
    logger.info(
        "Successfully transformed %s out of %s records.", len(outcome.valid), len(raw_data_list)
    )
    checked = None
    if guard is not None:
        checked = guard.check(outcome.valid, issues=getattr(source, "issues_by_link", None) or {})
        outcome.valid = checked.to_sink
        apply_updates(sink, checked.updates)
        extra.update(
            duplicates=len(checked.duplicates),
            joined=len(checked.joined) + len(swept.joined if swept else {}),
            pending=len(checked.pending),
        )

    logger.info("Phase 3: Load/Sink")
    # Emitido antes do sink, e fora do `if`: quando todos os itens são recusados,
    # o runner ainda precisa saber que a origem respondeu.
    emit_flow_stats(
        raw_count=listing_count,
        new_count=len(outcome.valid),
        deferred_count=len(getattr(transform, "deferred", [])),
        eligibility_pending=len(getattr(transform, "eligibility_pending", None) or []),
        visual_reads=visual_reads_of(transform),
        **error_stats(outcome.errors),
        **network_stats(source),
        **extra,
    )
    source_rejections = record_source_rejections(spec.fonte_key, source)
    transform_rejections = dict(getattr(transform, "rejections", None) or {})
    record_transform_rejections(spec, transform_rejections)
    retire_refused(sink, transform_rejections)
    record_transform_errors(spec.fonte_key, outcome.errors)
    result = PipelineResult(
        rejections={**source_rejections, **transform_rejections},
        errors=list(outcome.errors),
        deferred=list(getattr(transform, "deferred", None) or []),
    )
    if checked is not None:
        result.duplicates = dict(checked.duplicates)
        result.joined = dict(checked.joined)
        result.pending = list(checked.pending)

    if outcome.valid:
        persisted = sink.write(outcome.valid)
        add_many(
            spec.fonte_key,
            spec.processed_keys(persisted.values()),
            path=processed_index_path,
        )
        result.persisted = {d.link: d.nome for d in persisted.values()}
        result.agencies = {d.link: d.orgão_fomento for d in persisted.values()}
        record_continuous_flow(transform, persisted.values(), processed_index_path)
        reapply_after_write(sink, [d.link for d in persisted.values()], processed_index_path, today)
        cleanup_source(spec.fonte_key, sink)
        logger.info("Pipeline completed successfully.")
    else:
        logger.warning("No valid domains to sink. Pipeline finished with warnings.")
    return result
