"""
Respostas e rótulos nas issues do portal (spec 022, contracts/estados_indicacao.md).

O texto é decidido pelo estado do pedido, e `resposta_enviada` no registro diz qual já foi mandada: o
envio acontece em passo próprio (com `PORTAL_ISSUES_TOKEN`) e uma resposta que falhou volta na execução
seguinte. "Observações" do formulário nunca é repetida aqui.
"""

import logging
from dataclasses import dataclass
from datetime import date
from typing import Any, Dict, List, Optional

from src import indicadas_store as store

logger = logging.getLogger(__name__)

SIGNATURE = "\n\n— coletor do Portal de Editais (resposta automática)"

RECEIVED = "⏳ Indicação recebida; o portal vai gerar a leitura dessa página e um mantenedor a revisa antes de entrar."
QUEUED = "⏳ Na fila: {motivo}. Ela é processada assim que houver vaga."
REVIEWING = "🛠️ Leitura gerada e em revisão: {pr}."
APPROVED = "📡 A partir de agora o portal acompanha os editais de {instituicao} em {pagina}."
REFUSED = "❌ Fonte não cadastrada: {motivo}"
UNSUPPORTED = "❌ Não foi possível gerar a leitura dessa página: {motivo}. Se a página mudar, indique de novo."
CLOSED_WITHOUT_MERGE = "❌ A leitura gerada foi recusada na revisão. Indique de novo se quiser tentar outra vez."

BLOCK_REASONS = {
    store.BLOCK_COVERED: "o portal já lê os editais dessa instituição pelas fontes próprias.",
    store.BLOCK_GENERIC: "o link não é a página de uma instituição.",
    store.BLOCK_DUPLICATE: "essa página já é acompanhada.",
}
REASON_INVALID = "o link da página não é válido."
REASON_NOT_LISTING = (
    "a página não parece uma lista de editais. Indique a página onde a instituição lista os "
    "editais, não o link de um edital só."
)
REASON_UNREACHABLE_FINAL = "a página não abriu em 3 tentativas."

LABEL_PENDING = "fonte-pendente"
LABEL_PR_OPEN = "fonte-pr-aberto"
LABEL_APPROVED = "fonte-aprovada"
LABEL_UNSUPPORTED = "fonte-nao-suportada"
ALL_LABELS = (LABEL_PENDING, LABEL_PR_OPEN, LABEL_APPROVED, LABEL_UNSUPPORTED)


@dataclass(frozen=True)
class Reply:
    issue: int
    kind: str
    text: str
    close: bool
    label: Optional[str]


def block_text(block: str) -> str:
    return BLOCK_REASONS.get(block, block)


def desired(pedido: Dict[str, Any]) -> Optional[Reply]:
    """A resposta que a issue deveria ter agora, ou None (correção sem issue, ou nada a dizer)."""
    issue = pedido.get("issue")
    if issue is None:
        return None
    state, reason = pedido["estado"], pedido.get("motivo") or ""
    if state == store.PENDENTE:
        if reason and reason != "recebido":
            return Reply(issue, f"fila:{reason}", QUEUED.format(motivo=reason), False, LABEL_PENDING)
        return Reply(issue, "pendente", RECEIVED, False, LABEL_PENDING)
    if state == store.GERANDO:
        return None
    if state == store.PR_ABERTO:
        return Reply(issue, "pr_aberto", REVIEWING.format(pr=pedido.get("pr_url") or f"#{pedido.get('pr')}"), False, LABEL_PR_OPEN)
    if state == store.APROVADO:
        return Reply(issue, "aprovado", APPROVED.format(instituicao=pedido.get("instituicao") or "", pagina=pedido["pagina"]), True, LABEL_APPROVED)
    if state == store.BARRADO:
        return Reply(issue, "barrado", REFUSED.format(motivo=reason), True, None)
    if state == store.NAO_SUPORTADO:
        return Reply(issue, "nao_suportado", UNSUPPORTED.format(motivo=reason), True, LABEL_UNSUPPORTED)
    if state == store.FECHADO_SEM_MERGE:
        return Reply(issue, "fechado_sem_merge", CLOSED_WITHOUT_MERGE, True, None)
    return None


def send_all(data: Dict[str, Any], client, today: date) -> int:
    """
    Manda as respostas que faltam (uma por mudança de estado) e grava `resposta_enviada` no registro, em
    memória; o chamador regrava o arquivo. Falha numa issue vai para o log e é tentada de novo depois.
    """
    if not getattr(client, "can_reply", False):
        logger.info("Respostas das indicações puladas (sem PORTAL_ISSUES_TOKEN).")
        return 0
    sent = 0
    for pedido in sorted(data["pedidos"].values(), key=lambda p: (p["criado_em"], p["id"])):
        reply = desired(pedido)
        if reply is None or pedido.get("resposta_enviada") == reply.kind:
            continue
        try:
            client.comment(reply.issue, reply.text + SIGNATURE)
            if reply.label:
                _label(client, reply.issue, reply.label)
            if reply.close:
                client.close(reply.issue)
        except Exception as exc:
            logger.error("Falha ao responder a indicação #%s (%s): %s", reply.issue, type(exc).__name__, exc)
            continue
        pedido["resposta_enviada"] = reply.kind
        sent += 1
    return sent


def _label(client, issue: int, label: str) -> None:
    try:
        client.add_labels(issue, [label])
    except Exception as exc:  # o comentário é o registro que vale
        logger.warning("Rótulo %s não aplicado na indicação #%s (%s)", label, issue, type(exc).__name__)
