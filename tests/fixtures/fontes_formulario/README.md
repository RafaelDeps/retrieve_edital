# Fixtures da spec 018 (formulário "Indicar fonte de editais")

Corpos de issue no formato que o GitHub gera a partir do template
`.github/ISSUE_TEMPLATE/indicar-fonte.yml` do portal (RafaelDeps/portal_edital PR #26, 16/12/2026):
cada campo vira uma seção `### <rótulo>`; campo opcional vazio vira `_No response_`; caixas de
seleção viram `- [X]` (marcada) e `- [ ]`.

| Arquivo | Conteúdo |
|---------|----------|
| `issue_fonte_ufmg.md` | os cinco campos preenchidos, duas caixas de "Tipo de oferta" marcadas e "Observações" com texto |
| `issue_fonte_sem_exemplo.md` | sem exemplo, sem observações e nenhuma caixa marcada |

As páginas usadas nos cenários são as da spec 015, em `tests/fixtures/fontes_comunidade/`.
