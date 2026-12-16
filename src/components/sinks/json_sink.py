import hashlib
import json
import os
import logging
from pathlib import Path
from typing import Dict, Iterable, List, Tuple
from dataclasses import asdict
from src.core.interfaces import ISink
from src.domain.models import EditalDomain

CLOSED_STATUS = "encerrado"
# Campos do EditalDomain que só valem dentro do coletor (spec 017): não vão para o JSON.
INTERNAL_FIELDS = ("amends",)

logger = logging.getLogger(__name__)


def key_from_nome(nome: str, fallback: str = "edital_anonimo") -> str:
    """
    Same key used for the output filename base (no extension).
    Use this to build the processed index key for FAPES so source and sink stay in sync.
    """
    keepcharacters = (" ", ".", "_", "-")
    base = "".join(c for c in nome if c.isalnum() or c in keepcharacters).rstrip()
    if not base:
        return fallback
    if len(base) > 150:
        base = f"{base[:140]}_{hashlib.md5(nome.encode()).hexdigest()[:6]}"
    return base.replace(" ", "_").lower()


def record_of(item: EditalDomain) -> dict:
    """O dicionário gravado no JSON: o domínio sem os campos internos."""
    record = asdict(item)
    for name in INTERNAL_FIELDS:
        record.pop(name, None)
    return record


class LocalJSONSink(ISink[EditalDomain]):
    """
    Persists valid editais into JSON files in the local filesystem.
    """

    def __init__(self, output_dir: str = "data/output", archive_dir: str = None):
        self.output_dir = output_dir
        # Histórico de encerrados (spec 008): pasta irmã de output_dir. Um edital
        # nunca fica nas duas: gravar de novo (reabertura) apaga a cópia arquivada.
        self.archive_dir = archive_dir or str(Path(output_dir).parent / "arquivo")

    def _sanitize_filename(self, filename: str) -> str:
        """Removes invalid characters from a string to build a safe filename."""
        keepcharacters = (" ", ".", "_", "-")
        return "".join(c for c in filename if c.isalnum() or c in keepcharacters).rstrip()

    def basename_for(self, item: EditalDomain, index: int = 1) -> str:
        """Base filename (no .json) for this item; same logic as write() for the processed index."""
        base_name = self._sanitize_filename(item.nome)
        if not base_name:
            base_name = f"edital_anonimo_{index}"
        if len(base_name) > 150:
            base_name = f"{base_name[:140]}_{hashlib.md5(item.nome.encode()).hexdigest()[:6]}"
        return base_name.replace(" ", "_").lower()

    def _holds_same_edital(self, filepath: str, item: EditalDomain) -> bool:
        """
        True quando o arquivo existente é o mesmo edital — ou seja, gravar em cima
        é atualização legítima, não perda de dado.
        """
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                existing = json.load(f)
        except (OSError, ValueError) as e:
            logger.warning(
                "Não foi possível ler %s para comparar (%s); tratando como colisão.",
                filepath,
                e,
            )
            return False

        existing_link = (existing.get("link") or "").strip()
        if not existing_link:
            # Arquivo legado sem link: não há como distinguir os dois editais.
            # Mantém o comportamento histórico de sobrescrever, em vez de
            # multiplicar arquivos a cada execução.
            return True
        # Spec 019: o mesmo documento com outro `?v=` (cache da FAPES) é o mesmo edital.
        from src.components.transforms.source_identity import link_identity

        return link_identity(existing_link) == link_identity((item.link or "").strip())

    def _resolve_basename(self, item: EditalDomain, index: int) -> str:
        """
        Resolve o nome-base do arquivo, desviando de colisão entre editais distintos.

        Dois editais com o mesmo título produzem o mesmo slug e um sobrescrevia o
        outro em silêncio — com a chave de ambos gravada no registry, o perdido
        nunca voltava. O sufixo vem do `link`, não de um contador, para que
        reexecuções produzam sempre o mesmo nome e não gerem arquivo novo a cada
        rodada.
        """
        base_name = self.basename_for(item, index=index)
        filepath = os.path.join(self.output_dir, f"{base_name}.json")
        if not os.path.exists(filepath) or self._holds_same_edital(filepath, item):
            return base_name

        discriminator = hashlib.md5(
            (item.link or item.nome).encode()
        ).hexdigest()[:6]
        resolved = f"{base_name}_{discriminator}"
        logger.info(
            "Colisão de nome para '%s': gravando como %s.json para não sobrescrever outro edital.",
            item.nome[:60],
            resolved,
        )
        return resolved

    def write(self, items: List[EditalDomain]) -> Dict[str, EditalDomain]:
        """
        Persiste os editais e devolve o que de fato foi para o disco, indexado pelo
        nome-base do arquivo.

        O retorno existe para que o flow registre no índice apenas o que foi
        gravado, e com a chave correta:

        - fluxos que deduplicam por link usam `.values()`;
        - o fluxo FAPES, que deduplica pelo nome do arquivo, usa `.keys()` — assim
          a chave acompanha o sufixo quando houve colisão, em vez de ficar
          dessincronizada do arquivo real.

        Registrar um edital cuja gravação falhou o marcaria como processado sem
        arquivo correspondente, e ele nunca seria recoletado.
        """
        if not items:
            logger.warning("No items to persist.")
            return {}

        # Ensure output directory exists
        os.makedirs(self.output_dir, exist_ok=True)

        persisted: Dict[str, EditalDomain] = {}
        for idx, item in enumerate(items, start=1):
            base_name = self._resolve_basename(item, index=idx)
            filepath = os.path.join(self.output_dir, f"{base_name}.json")

            try:
                with open(filepath, 'w', encoding='utf-8') as f:
                    json.dump(record_of(item), f, ensure_ascii=False, indent=4)
                logger.debug(f"Saved {filepath}")
                persisted[base_name] = item
            except OSError as e:
                logger.error(f"Failed to write {filepath}: {e}")
                # Continuing the loop per pipeline fault-tolerance
                continue

        logger.info(
            f"Successfully persisted {len(persisted)} of {len(items)} editais to {self.output_dir}"
        )
        self._remove_archived_copies({(item.link or "").strip() for item in persisted.values()})
        return persisted

    def _remove_archived_copies(self, links) -> int:
        """Apaga do arquivo os editais que acabaram de ser gravados em output_dir."""
        links = {link for link in links if link}
        archive = Path(self.archive_dir)
        if not links or not archive.is_dir():
            return 0
        removed = 0
        for path in archive.glob("*.json"):
            try:
                link = (json.loads(path.read_text(encoding="utf-8")).get("link") or "").strip()
            except (OSError, ValueError, AttributeError):
                continue
            if link in links:
                path.unlink()
                logger.info("Edital reaberto: cópia arquivada removida (%s)", path.name)
                removed += 1
        return removed

    # ---- manutenção dos arquivos já gravados ------------------------------

    def load_saved(self, fonte_key: str) -> Dict[str, Tuple[str, dict]]:
        """
        Os JSONs gravados de uma fonte, como {link: (caminho, conteúdo)}.

        Arquivo ilegível ou sem link fica de fora, com aviso: não há como saber a
        que chamada ele pertence.
        """
        saved: Dict[str, Tuple[str, dict]] = {}
        for path in sorted(Path(self.output_dir).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                logger.warning("JSON ilegível ignorado (%s): %s", path.name, exc)
                continue
            if not isinstance(data, dict) or data.get("fonte_key") != fonte_key:
                continue
            link = (data.get("link") or "").strip()
            if not link:
                logger.warning("JSON da fonte %s sem link ignorado: %s", fonte_key, path.name)
                continue
            saved[link] = (str(path), data)
        return saved

    def update_existing(self, path: str, data: dict) -> bool:
        """
        Grava por cima de um JSON já publicado o conteúdo decidido fora do sink
        (complemento ou alteração da comunidade, spec 017). Só persiste.
        """
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=4)
        except OSError as exc:
            logger.error("Falha ao atualizar %s: %s", path, exc)
            return False
        return True

    def remove_files(self, paths) -> int:
        """Apaga os arquivos indicados (decisão da limpeza da spec 019); erro por arquivo vai para o log."""
        removed = 0
        for path in paths:
            try:
                os.remove(path)
                removed += 1
            except FileNotFoundError:
                continue
            except OSError as exc:
                logger.error("Falha ao apagar %s: %s", path, exc)
        return removed

    def mark_closed(self, path: str) -> bool:
        """Troca só o status do arquivo para encerrado; o resto fica como está."""
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            data["status"] = CLOSED_STATUS
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, indent=4)
        except (OSError, json.JSONDecodeError) as exc:
            logger.error("Falha ao marcar como encerrado %s: %s", path, exc)
            return False
        return True

    def retire_links(self, remove: Iterable[str] = (), close: Iterable[str] = ()) -> Tuple[int, int]:
        """
        Executa a decisão do roteiro sobre arquivos já gravados de itens que a
        releitura recusou (spec 010): apaga os de `remove` e marca como
        encerrados os de `close`. Devolve (apagados, encerrados).
        """
        remove, close = set(filter(None, remove)), set(filter(None, close)) - set(remove)
        if not remove and not close:
            return 0, 0
        removed = closed = 0
        for path in Path(self.output_dir).glob("*.json"):
            try:
                link = (json.loads(path.read_text(encoding="utf-8")).get("link") or "").strip()
            except (OSError, json.JSONDecodeError, AttributeError):
                continue
            if link in remove:
                path.unlink()
                logger.info("Recusado na releitura, arquivo removido: %s", path.name)
                removed += 1
            elif link in close and self.mark_closed(str(path)):
                logger.info("Recusado na releitura por prazo, marcado encerrado: %s", path.name)
                closed += 1
        return removed, closed

    def remove_older_duplicates(self, links: Iterable[str]) -> int:
        """
        Remove JSONs repetidos do mesmo edital, mantendo o mais recente.

        Se a releitura devolver outro título, o arquivo novo nasce com outro nome
        e o antigo fica; os dois teriam o mesmo link.
        """
        wanted = set(links)
        by_link: Dict[str, List[Path]] = {}
        for path in Path(self.output_dir).glob("*.json"):
            try:
                link = (json.loads(path.read_text(encoding="utf-8")).get("link") or "").strip()
            except (OSError, json.JSONDecodeError, AttributeError):
                continue
            if link in wanted:
                by_link.setdefault(link, []).append(path)
        removed = 0
        for paths in by_link.values():
            paths.sort(key=lambda p: p.stat().st_mtime, reverse=True)
            for stale in paths[1:]:
                stale.unlink()
                logger.info("Duplicata removida (mesmo link): %s", stale.name)
                removed += 1
        return removed
