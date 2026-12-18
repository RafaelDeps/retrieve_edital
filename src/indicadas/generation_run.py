"""
Passo "Gerar" do job `gerar-fontes` (spec 022, contracts/geracao_ci.md).

Escolhe os pedidos pendentes (travas e tetos), busca a página, roda o laço de até 3 tentativas por pedido
(`generator.attempt`), monta o relatório da leitura real e deixa os arquivos numa pasta de trabalho. Não
abre PR nem responde issue (passos próprios, com tokens próprios). O resultado vai em `resultado.json`.

Falha de um pedido não impede os outros. IA indisponível interrompe o passo sem contar tentativa.
"""

import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from src import indicadas_store as store
from src.components.sources.listing_links import candidate_links
from src.components.transforms.edital_normalizer import EditalNormalizer
from src.components.transforms.extraction_service import AIUnavailableError
from src.indicadas import discovery, generator, report

logger = logging.getLogger(__name__)

RESULT_FILE = "resultado.json"
REASON_OPEN_PRS = "teto de PRs abertos"
REASON_WEEK = "limite semanal de PRs"
REASON_RUN_CAP = "limite de pedidos por execução"
REASON_AI = "IA indisponível"
MIN_LINKS_FOR_STATIC = 2
STALE_GENERATING_DAYS = 1


@dataclass
class RunSummary:
    processed: int = 0
    generated: int = 0
    failed: int = 0
    pending: Dict[str, str] = field(default_factory=dict)
    open_prs: int = 0
    week_prs: int = 0
    stopped_by_ai: bool = False


def friendly_reason(failure: str, html: str, page: str, fetch_error: str = "") -> str:
    """O motivo da falha em linguagem clara, para a issue."""
    if fetch_error:
        if re.search(r"\b(401|403)\b", fetch_error):
            return "a página pede login ou bloqueia o robô"
        return "a página não abriu"
    if failure.startswith("verificação estática"):
        return "o código gerado não passou na verificação de segurança"
    if "0 links" in failure:
        if len(candidate_links(html, page)) < MIN_LINKS_FOR_STATIC:
            return "a página só carrega por JavaScript ou não lista editais em links"
        return "o código gerado não achou os editais da página"
    if "não devolveu código" in failure:
        return "a IA não conseguiu escrever o código"
    return "o código gerado não passou nos testes"


def _release_stale(data: Dict[str, Any], today: date) -> None:
    """Pedido `gerando` de execução anterior (o passo de PR falhou) volta para a fila."""
    for pedido in data["pedidos"].values():
        if pedido["estado"] == store.GERANDO and date.fromisoformat(pedido["atualizado_em"]) <= today - timedelta(days=STALE_GENERATING_DAYS):
            store.transition(data, pedido["id"], store.PENDENTE, today, "recebido")


def _existing_keys(data: Dict[str, Any], scrapers_dir: str) -> tuple:
    keys = set(data["fontes"])
    keys.update(scraper.fonte_key for scraper in discovery.discover(scrapers_dir).scrapers)
    keys.update(p["fonte_key"] for p in data["pedidos"].values() if p.get("fonte_key") and p["estado"] in (store.GERANDO, store.PR_ABERTO))
    return tuple(keys)


def _request(pedido: Dict[str, Any], repo_root: str) -> generator.GenerationRequest:
    if pedido["tipo"] == store.TIPO_CORRECAO:
        path = os.path.join(repo_root, generator.SCRAPER_PATH.format(key=pedido["fonte_key"]))
        old = open(path, encoding="utf-8").read() if os.path.isfile(path) else ""
        return generator.GenerationRequest(pedido["id"], pedido["instituicao"], pedido["pagina"], "correcao",
                                           pedido["fonte_key"], old, pedido.get("motivo") or "")
    return generator.GenerationRequest(pedido["id"], pedido["instituicao"], pedido["pagina"])


def _fetch(pedido, fetch_html, render_html, use_browser):
    """HTML da página (estático; com o navegador se vier sem links) e o erro, se houve."""
    try:
        html = fetch_html(pedido["pagina"])
    except Exception as exc:
        return "", f"{type(exc).__name__}: {exc}"
    if use_browser and render_html is not None and len(candidate_links(html, pedido["pagina"])) < MIN_LINKS_FOR_STATIC:
        try:
            html = render_html(pedido["pagina"])
        except Exception as exc:
            logger.warning("Leitura com navegador falhou (%s): %s", type(exc).__name__, pedido["pagina"])
    return html, ""


def _origin_text(pedido: Dict[str, Any]) -> str:
    if pedido["tipo"] == store.TIPO_CORRECAO:
        return f"Correção: {pedido.get('motivo') or 'a fonte deixou de ler editais'}."
    if pedido.get("issue"):
        return f"Gerado pelo coletor a partir de RafaelDeps/portal_edital#{pedido['issue']}."
    return "Gerado pelo coletor."


def run(
    registry_path: str,
    repo_root: str,
    work_dir: str,
    today: date,
    ai: Any,
    fetch_html: Callable[[str], str],
    pr_client: Any,
    fetch_document: Callable,
    render_html: Optional[Callable[[str], str]] = None,
    environ=os.environ,
) -> RunSummary:
    """O passo inteiro; grava o registro e `resultado.json`, e devolve o resumo."""
    summary = RunSummary()
    work_dir = os.path.abspath(work_dir)  # o passo de PR lê `staging` do resultado: sempre absoluto
    data = store.load(registry_path)
    _release_stale(data, today)
    waiting = store.pending(data)
    results: List[Dict[str, Any]] = []
    if not waiting:
        store.save(data, registry_path)
        _write_results(work_dir, results)
        return summary

    try:
        open_prs, week_prs = pr_client.open_count(), pr_client.week_count(today)
    except Exception as exc:
        logger.error("PRs de geração não contados (%s): nada será gerado nesta execução.", exc)
        _write_results(work_dir, results)
        return summary
    summary.open_prs, summary.week_prs = open_prs, week_prs
    max_open, max_week = store.setting(store.MAX_PRS_OPEN_ENV, environ), store.setting(store.MAX_PRS_WEEK_ENV, environ)
    max_run, tries = store.setting(store.MAX_PER_RUN_ENV, environ), store.setting(store.ATTEMPTS_PER_DAY_ENV, environ)
    use_browser = store.browser_enabled(environ)
    scrapers_dir = os.path.join(repo_root, os.path.dirname(generator.SCRAPER_PATH))
    example_path = os.path.join(repo_root, generator.EXAMPLE_PATH)
    example_code = open(example_path, encoding="utf-8").read() if os.path.isfile(example_path) else ""
    done = 0
    for pedido in waiting:
        if summary.stopped_by_ai:
            summary.pending[pedido["id"]] = REASON_AI
            continue
        reason = (
            REASON_OPEN_PRS if summary.open_prs >= max_open
            else REASON_WEEK if summary.week_prs >= max_week
            else REASON_RUN_CAP if done >= max_run
            else ""
        )
        if reason:
            pedido["motivo"] = reason
            summary.pending[pedido["id"]] = reason
            continue
        done += 1
        summary.processed += 1
        outcome = _generate_one(pedido, data, today, ai, fetch_html, render_html, use_browser, repo_root, work_dir,
                                scrapers_dir, example_code, tries, fetch_document, summary)
        if outcome is not None:
            results.append(outcome)
            if outcome["ok"]:
                summary.open_prs += 1
                summary.week_prs += 1
    store.save(data, registry_path)
    _write_results(work_dir, results)
    return summary


def _generate_one(pedido, data, today, ai, fetch_html, render_html, use_browser, repo_root, work_dir,
                  scrapers_dir, example_code, tries, fetch_document, summary) -> Optional[Dict[str, Any]]:
    store.transition(data, pedido["id"], store.GERANDO, today, pedido.get("motivo") or "")
    staging = os.path.join(work_dir, pedido["id"])
    request = _request(pedido, repo_root)
    failure, html, fetch_error = "", "", ""
    while store.attempts_today(pedido, today) < tries:
        html, fetch_error = _fetch(pedido, fetch_html, render_html, use_browser)
        if fetch_error:
            failure = f"a página não abriu ({fetch_error})"
            store.record_attempt(pedido, today, failure)
            continue
        try:
            result = generator.attempt(ai, request, html, staging, existing_keys=_existing_keys(data, scrapers_dir),
                                       example_code=example_code, previous_failure=failure, today=today)
        except AIUnavailableError as exc:
            logger.warning("Geração adiada (IA indisponível: %s): %s", exc.reason, pedido["id"])
            store.transition(data, pedido["id"], store.PENDENTE, today, "recebido")
            summary.stopped_by_ai = True
            summary.pending[pedido["id"]] = REASON_AI
            return None
        except Exception as exc:  # falha da IA (503, resposta quebrada) conta como tentativa, nunca derruba o passo
            failure = f"a IA falhou: {type(exc).__name__}"
            logger.warning("Tentativa do pedido %s falhou (%s): %s", pedido["id"], type(exc).__name__, exc)
            store.record_attempt(pedido, today, failure)
            continue
        if result.ok:
            return _finish(pedido, data, today, result, request, staging, ai, fetch_document, html, summary)
        failure = result.falha
        logger.info("Tentativa %s do pedido %s falhou: %s", store.attempts_today(pedido, today) + 1, pedido["id"], failure)
        store.record_attempt(pedido, today, failure)
    motive = friendly_reason(failure, html, pedido["pagina"], fetch_error)
    store.transition(data, pedido["id"], store.NAO_SUPORTADO, today, motive)
    summary.failed += 1
    logger.warning("Pedido %s não suportado: %s (%s)", pedido["id"], motive, failure)
    return {"pedido": pedido["id"], "ok": False, "motivo": motive}


def _finish(pedido, data, today, result, request, staging, ai, fetch_document, html, summary) -> Dict[str, Any]:
    found = discovery.discover(os.path.join(staging, os.path.dirname(generator.SCRAPER_PATH)))
    scraper = next(s for s in found.scrapers if s.fonte_key == result.fonte_key)
    transform = EditalNormalizer(extraction_service=ai, today=today)
    built = report.build(scraper, html, transform, today=today, max_items=store.setting(store.REPORT_MAX_ENV),
                         fetch_document=fetch_document)
    relative = generator.REPORT_PATH.format(key=result.fonte_key)
    os.makedirs(os.path.dirname(os.path.join(staging, relative)), exist_ok=True)
    with open(os.path.join(staging, relative), "w", encoding="utf-8") as handle:
        handle.write(built.markdown)
    pedido["fonte_key"] = result.fonte_key
    pedido["codigo_hash"] = hashlib.sha256(result.codigo.encode("utf-8")).hexdigest()
    summary.generated += 1
    version = int(pedido["id"].rsplit("-", 1)[1]) + 1 if pedido["tipo"] == store.TIPO_CORRECAO else 1
    return {"pedido": pedido["id"], "ok": True, "fonte_key": result.fonte_key, "nome": scraper.nome, "pagina": scraper.pagina,
            "tipo": pedido["tipo"], "versao": version, "staging": staging, "origem": _origin_text(pedido),
            "relatorio": built.markdown}


def _write_results(work_dir: str, results: List[Dict[str, Any]]) -> None:
    os.makedirs(work_dir, exist_ok=True)
    with open(os.path.join(work_dir, RESULT_FILE), "w", encoding="utf-8") as handle:
        json.dump(results, handle, ensure_ascii=False, indent=1)
