# Quickstart & Validation Guide: Mensagens Editoriais Ricas no Telegram

**Feature**: `001-rich-telegram-recommendations`  
**Date**: 2026-11-30

## Pré-requisitos

- Python 3.12+ e ambiente virtual ativado (`.venv`)
- Dependências instaladas (`pip install -r requirements.txt`)
- Para prévia enriquecida com IA: `GEMINI_API_KEY` configurada no `.env` (sem chave, o fluxo valida automaticamente o modo de contingência determinística)
- Para modo prévia (sem envio real ao Telegram): deixar `TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID` vazios

## Cenários de Validação

### 1. Suíte de testes unitários offline (independente de data)

Executa toda a suíte — incluindo os novos testes de projetos/grupos do Horizon, enriquecimento sob demanda, composição editorial (IA mockada + contingência), renderização, divisão multiparte e envio atômico por edital:

```bash
pytest
pytest --fake-date=2030-06-15
```

**Resultado esperado**: 100% dos testes passando nas duas datas, sem chamadas de rede reais.

### 2. Validação da prévia editorial local (sem enviar ao Telegram)

Executa o fluxo de recomendação em modo prévia para inspecionar as mensagens editoriais geradas no log:

```bash
TELEGRAM_BOT_TOKEN= TELEGRAM_CHAT_ID= python -m src.flows.recommend_flow
```

**Resultado esperado**:
- Cada novo edital recomendado (brasileiro ou Horizon Europe) aparece como uma unidade editorial separada contendo `Subject:`, saudação, resumo executivo, linhas (quando existirem), aderência ao campus + link do Horizon, docentes com projetos/períodos ou áreas reais, grupos de pesquisa aderentes, nota de lista aberta, direcionamento prático, prazos, chamada para articulação com `[data]` e `[data/local/link]`, links úteis e assinatura institucional.
- Lembretes de prazo continuam em bloco compacto ao final.
- Nenhum edital é marcado como enviado em `registry/recomendacoes_enviadas.json` no modo prévia.

### 3. Validação do modo de contingência determinística (sem chave de IA)

```bash
GEMINI_API_KEY= MISTRAL_API_KEY= TELEGRAM_BOT_TOKEN= TELEGRAM_CHAT_ID= python -m src.flows.recommend_flow
```

**Resultado esperado**:
- Com embeddings já em cache, o fluxo não falha ao compor o texto editorial: cai automaticamente na contingência determinística (FR-018), gerando a mensagem estruturada com os fatos coletados do edital e evidências do Horizon.

### 4. Validação de customização de assinatura e limites

```bash
RECOMENDACAO_MAX_PROFESSORES=8 \
RECOMENDACAO_MAX_GRUPOS=3 \
RECOMENDACAO_ASSINATURA_NOME="Coordenação de Pesquisa" \
RECOMENDACAO_ASSINATURA_SETOR="DPPGE – Campus Serra" \
RECOMENDACAO_ASSINATURA_EMAIL="pesquisa@ifes.edu.br" \
TELEGRAM_BOT_TOKEN= TELEGRAM_CHAT_ID= \
python -m src.flows.recommend_flow
```

**Resultado esperado**:
- As mensagens de prévia respeitam os novos limites e exibem a assinatura customizada no fechamento.
