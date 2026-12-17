"""
Checagem contra o acervo dos editais vindos da comunidade (spec 017).

Fica entre a transformação e a gravação dos fluxos da comunidade (indicação
avulsa, spec 009, e leitura diária, spec 015). Para cada edital lido:

- **duplicata**: o mesmo edital já está no acervo (outro link). Não grava; o link
  fica registrado enquanto o original existir; campos vazios do original são
  completados (FR-011);
- **alteração** (retificação, errata, prorrogação…) de um edital do acervo: não
  vira card; o documento entra nos anexos do original e os campos que ela muda
  passam a valer (FR-014, FR-015);
- **alteração pendente**: o original ainda não está no acervo; ela fica guardada
  com os dados já lidos e entra quando ele chegar (FR-016, FR-028);
- **novo**: segue para o sink como hoje.

Num edital de fonte própria, o que a comunidade junta vai também para
`registry/complementos_comunidade.json` e é reaplicado sempre que a fonte
regravar o JSON (`reapply_complements`, FR-024).

Decide e devolve as atualizações `(caminho, dados)`; quem grava é o sink.
"""

import json
import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Callable, Dict, Iterable, List, Optional, Tuple

from src import community_complements_store as store
from src.components.sinks.json_sink import record_of
from src.components.transforms import collection_index
from src.components.transforms.collection_index import PublishedEdital
from src.components.transforms.complement_rules import (
    amended_fields,
    completable_fields,
    is_empty,
    merge_complement,
    retire,
)
from src.components.transforms.edital_identity import (
    AmendmentTarget,
    agency_keys,
    amendment_target,
    fonte_label,
    same_edital,
    signature,
)
from src.domain.models import EditalDomain

logger = logging.getLogger(__name__)

AMENDMENT_PREFIX = "[ALTERAÇÃO] "
JOINED_REPLY = "✅ Juntado ao edital {nome} como alteração"

Update = Tuple[str, Dict]

# Campos que contam para escolher, entre dois itens do mesmo edital no lote, o que vira card (spec 023).
FILLED_FIELDS = (
    "descrição", "data_abertura", "data_encerramento", "cronograma", "anexos", "publico_alvo",
    "ambito_geografico", "valor_estimado", "trl_exigido", "elegibilidade",
)


def filled_fields(item: EditalDomain) -> int:
    """Quantos campos de `FILLED_FIELDS` o item traz preenchidos."""
    return sum(1 for field_name in FILLED_FIELDS if not is_empty(getattr(item, field_name, None)))


@dataclass
class GuardOutcome:
    to_sink: List[EditalDomain] = field(default_factory=list)
    duplicates: Dict[str, Tuple[str, str]] = field(default_factory=dict)  # link -> (fonte, link original)
    joined: Dict[str, str] = field(default_factory=dict)  # link -> nome do original
    pending: List[str] = field(default_factory=list)
    updates: List[Update] = field(default_factory=list)


def _read_json(path: str) -> Dict:
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _clean_name(nome: str) -> str:
    return nome[len(AMENDMENT_PREFIX):] if (nome or "").startswith(AMENDMENT_PREFIX) else (nome or "")


def amendment_of(item: EditalDomain) -> Optional[AmendmentTarget]:
    """O edital que este item altera: o marcado pela fonte, ou o reconhecido pelo nome e pela descrição."""
    amends = getattr(item, "amends", None) or {}
    agencies = agency_keys(item.orgão_fomento or "", item.nome or "")
    if amends.get("numero") and amends.get("ano"):
        return AmendmentTarget(int(amends["numero"]), int(amends["ano"]), agencies)
    found = amendment_target(_clean_name(item.nome), item.link or "", "", item.descrição or "", item.orgão_fomento or "")
    return found


def amendment_attachment(titulo: str, link: str) -> Dict[str, str]:
    kind = "pdf" if link.lower().split("?")[0].endswith(".pdf") else "página"
    return {"titulo": _clean_name(titulo) or link, "link": link, "tipo": kind}


class CollectionGuard:
    def __init__(
        self,
        output_dir: str = collection_index.DEFAULT_OUTPUT_DIR,
        archive_dir: str = collection_index.DEFAULT_ARCHIVE_DIR,
        store_path: str = store.DEFAULT_PATH,
        today: Optional[date] = None,
        index_loader: Optional[Callable[[str, str], List[PublishedEdital]]] = None,
    ):
        self.output_dir = output_dir
        self.archive_dir = archive_dir
        self.store_path = store_path
        self.today = today or date.today()
        self.index_loader = index_loader or collection_index.load

    # ---- links que não precisam ser lidos de novo -------------------------------------

    def resolved_links(self) -> set:
        """Duplicatas cujo original ainda existe e alterações pendentes (R8)."""
        try:
            data = store.load(self.store_path)
            index = self.index_loader(self.output_dir, self.archive_dir)
        except Exception as exc:
            logger.error("Links resolvidos pela comunidade não carregados (%s): %s", type(exc).__name__, exc)
            return set()
        before = dict(data["duplicatas"])
        active = store.active_duplicates(data, {item.link for item in index})
        if data["duplicatas"] != before:
            store.save(data, self.store_path)
        return active | store.pending_links(data)

    # ---- checagem ---------------------------------------------------------------------

    def check(self, items: List[EditalDomain], issues: Optional[Dict[str, int]] = None) -> GuardOutcome:
        outcome = GuardOutcome()
        try:
            index = self.index_loader(self.output_dir, self.archive_dir)
            data = store.load(self.store_path)
        except Exception as exc:
            logger.error("Checagem contra o acervo pulada (%s): %s", type(exc).__name__, exc)
            outcome.to_sink = list(items)
            return outcome
        issues = issues or {}
        before = json.dumps(data, sort_keys=True)
        for item in items:
            try:
                self._check_one(item, index, data, issues, outcome)
            except Exception as exc:
                logger.warning("Checagem contra o acervo falhou para %s (%s): %s", item.link, type(exc).__name__, exc)
                if not getattr(item, "amends", None):
                    outcome.to_sink.append(item)
        if json.dumps(data, sort_keys=True) != before:
            store.save(data, self.store_path)
        return outcome

    def _check_one(self, item, index, data, issues, outcome: GuardOutcome) -> None:
        link = (item.link or "").strip()
        target = amendment_of(item)
        if target is not None:
            self._amendment(item, link, target, index, data, issues, outcome)
            return
        original = collection_index.find(
            index, signature(item.nome, item.orgão_fomento or "", item.data_encerramento or ""), exclude_link=link
        )
        if original is None:
            self._add_to_batch(item, link, data, outcome)
            return
        fonte = fonte_label(original.fonte_key)
        logger.info("Já está no portal por %s: %s (%s) = %s", fonte, item.nome[:70], link, original.link)
        store.record_duplicate(data, link, original.link, original.fonte_key, self.today)
        outcome.duplicates[link] = (fonte, original.link)
        publicado = _read_json(original.caminho)
        completados = completable_fields(publicado, record_of(item))
        if completados:
            self._apply(original, publicado, {"completados": completados}, data, link, outcome)
            logger.info("Edital %s: campos completados pela comunidade: %s", original.nome[:70], ", ".join(completados))

    # ---- repetidos dentro do mesmo lote (spec 023) -----------------------------------------

    def _add_to_batch(self, item: EditalDomain, link: str, data, outcome: GuardOutcome) -> None:
        """
        O item não está no acervo. Se outro item já aceito do mesmo lote é o mesmo edital, fica um só:
        o de mais campos preenchidos (empate: o primeiro) e o outro vira repetido registrado, cedendo
        ao escolhido os campos completáveis que ele não tem.
        """
        sig = signature(item.nome, item.orgão_fomento or "", item.data_encerramento or "")
        twin = next(
            (
                kept for kept in outcome.to_sink
                if (kept.link or "").strip() != link
                and same_edital(sig, signature(kept.nome, kept.orgão_fomento or "", kept.data_encerramento or ""))
            ),
            None,
        )
        if twin is None:
            outcome.to_sink.append(item)
            return
        if filled_fields(item) > filled_fields(twin):
            outcome.to_sink[outcome.to_sink.index(twin)] = item
            keep, drop = item, twin
        else:
            keep, drop = twin, item
        self._join_batch_duplicate(keep, drop, data, outcome)

    def _join_batch_duplicate(self, keep: EditalDomain, drop: EditalDomain, data, outcome: GuardOutcome) -> None:
        keep_link, drop_link = (keep.link or "").strip(), (drop.link or "").strip()
        fonte = fonte_label(keep.fonte_key)
        logger.info("Já está no portal por %s: %s (%s) = %s", fonte, drop.nome[:70], drop_link, keep_link)
        store.record_duplicate(data, drop_link, keep_link, keep.fonte_key, self.today)
        outcome.duplicates[drop_link] = (fonte, keep_link)
        # Quem já tinha sido juntado ao item que perdeu passa a apontar para o escolhido.
        for other, (_, original_link) in list(outcome.duplicates.items()):
            if original_link == drop_link and other != drop_link:
                outcome.duplicates[other] = (fonte, keep_link)
                store.record_duplicate(data, other, keep_link, keep.fonte_key, self.today)
        completados = completable_fields(record_of(keep), record_of(drop))
        for field_name, value in completados.items():
            setattr(keep, field_name, value)
        if completados:
            logger.info("Edital %s: campos completados pela comunidade: %s", keep.nome[:70], ", ".join(completados))

    def _amendment(self, item, link, target, index, data, issues, outcome: GuardOutcome) -> None:
        original = collection_index.find_target(index, target)
        record = record_of(item)
        anexo = amendment_attachment(item.nome, link)
        alterados = amended_fields(record)
        if original is None:
            logger.info("Alteração de edital fora do portal: %s (edital %s/%s)", link, target.numero, target.ano)
            store.add_pending(
                data,
                link,
                {
                    "numero": target.numero,
                    "ano": target.ano,
                    "orgaos": sorted(target.orgaos),
                    "anexo": anexo,
                    "alterados": alterados,
                    "issue": issues.get(link),
                },
                self.today,
            )
            outcome.pending.append(link)
            return
        publicado = _read_json(original.caminho)
        changed = self._apply(original, publicado, {"anexos": [anexo], "alterados": alterados}, data, link, outcome)
        logger.info(
            "Alteração juntada ao edital %s: %s (campos: %s)",
            original.nome[:70], link, ", ".join(f for f in changed if f != "anexos") or "nenhum",
        )
        outcome.joined[link] = original.nome
        # Juntada, a alteração não é lida de novo enquanto o original existir.
        store.record_duplicate(data, link, original.link, original.fonte_key, self.today)

    def _apply(self, original: PublishedEdital, publicado: Dict, complemento: Dict, data, origem: str, outcome) -> List[str]:
        if original.own_source:
            store.upsert_complement(
                data, original.link, original.fonte_key, self.today, origem,
                anexos=complemento.get("anexos") or [],
                alterados=complemento.get("alterados"),
                completados=complemento.get("completados"),
            )
        merged, changed = merge_complement(publicado, complemento, self.today)
        if changed:
            outcome.updates.append((original.caminho, merged))
        return changed

    # ---- pendentes e reaplicação --------------------------------------------------------

    def sweep_pending(self) -> GuardOutcome:
        """
        Junta as alterações pendentes cujo original já está no acervo, sem nova
        leitura (FR-028), e descarta as vencidas. Respostas de indicação vão para
        a fila do store.
        """
        outcome = GuardOutcome()
        try:
            data = store.load(self.store_path)
            if not data["pendentes"]:
                return outcome
            index = self.index_loader(self.output_dir, self.archive_dir)
        except Exception as exc:
            logger.error("Alterações pendentes não verificadas (%s): %s", type(exc).__name__, exc)
            return outcome
        for link in store.expired_pending(data, self.today):
            entry = data["pendentes"].pop(link)
            logger.info("Alteração pendente descartada após %s dias: %s", store.pending_ttl_days(), link)
            del entry
        for link in list(data["pendentes"]):
            entry = data["pendentes"][link]
            target = AmendmentTarget(int(entry["numero"]), int(entry["ano"]), frozenset(entry.get("orgaos") or []))
            original = collection_index.find_target(index, target)
            if original is None:
                continue
            publicado = _read_json(original.caminho)
            self._apply(
                original, publicado,
                {"anexos": [entry["anexo"]], "alterados": entry.get("alterados") or {}},
                data, link, outcome,
            )
            logger.info("Alteração pendente juntada ao edital %s: %s", original.nome[:70], link)
            outcome.joined[link] = original.nome
            store.record_duplicate(data, link, original.link, original.fonte_key, self.today)
            if entry.get("issue"):
                store.queue_reply(data, int(entry["issue"]), JOINED_REPLY.format(nome=original.nome))
            del data["pendentes"][link]
        store.save(data, self.store_path)
        return outcome


def reapply_complements(
    links: Iterable[str],
    output_dir: str = collection_index.DEFAULT_OUTPUT_DIR,
    archive_dir: str = collection_index.DEFAULT_ARCHIVE_DIR,
    store_path: str = store.DEFAULT_PATH,
    today: Optional[date] = None,
    index_loader: Optional[Callable[[str, str], List[PublishedEdital]]] = None,
) -> List[Update]:
    """
    Depois que uma fonte própria regravou estes links: tira do complemento o que a
    fonte já traz (FR-025) e aplica o resto de novo (FR-024). Complemento vazio,
    ou de edital que saiu do acervo, é apagado.
    """
    today = today or date.today()
    links = {link for link in links if link}
    try:
        data = store.load(store_path)
    except store.ComplementsStoreError as exc:
        logger.error("Complementos da comunidade não reaplicados: %s", exc)
        return []
    wanted = links & set(data["complementos"])
    if not wanted:
        return []
    try:
        index = (index_loader or collection_index.load)(output_dir, archive_dir)
    except Exception as exc:
        logger.error("Complementos da comunidade não reaplicados (%s): %s", type(exc).__name__, exc)
        return []
    updates: List[Update] = []
    for link in sorted(wanted):
        original = collection_index.by_link(index, link)
        if original is None:
            logger.info("Complemento apagado (o edital saiu do acervo): %s", link)
            del data["complementos"][link]
            continue
        try:
            publicado = _read_json(original.caminho)
        except (OSError, ValueError) as exc:
            logger.warning("Complemento não reaplicado em %s (%s).", original.caminho, exc)
            continue
        entry, removed = retire(data["complementos"][link], publicado)
        for what in removed:
            logger.info("Complemento retirado de %s: %s (a fonte já traz)", original.nome[:70], what)
        if store.is_empty_complement(entry):
            del data["complementos"][link]
            continue
        data["complementos"][link] = entry
        merged, changed = merge_complement(publicado, entry, today)
        if changed:
            logger.info("Complemento da comunidade reaplicado em %s: %s", original.nome[:70], ", ".join(changed))
            updates.append((original.caminho, merged))
    store.save(data, store_path)
    return updates
