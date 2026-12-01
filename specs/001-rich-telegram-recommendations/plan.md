# Implementation Plan: Mensagens Editoriais Ricas de Recomendação no Telegram

**Branch**: `001-rich-telegram-recommendations` | **Date**: 2026-11-30 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-rich-telegram-recommendations/spec.md`

## Summary

Transformar as mensagens semanais de recomendação de editais no Telegram (`src/flows/recommend_flow.py` e `src/recommendation/*`) de uma lista compacta de títulos e tags em **informes editoriais completos e prontos para encaminhamento**, contendo assunto (`Subject:`) com valores de destaque, saudação, resumo executivo, linhas/grupos temáticos, avaliação de aderência ao campus, lista de até 8 docentes e até 3 grupos de pesquisa do Horizon com evidências factuais (projetos com períodos/papel ou áreas de atuação), nota de lista aberta, direcionamento prático para a proposta, cronograma detalhado, chamada para articulação com `[data]` e `[data/local/link]`, links úteis e assinatura institucional configurável.

A abordagem técnica combina:
1. Enriquecimento dos perfis carregados do Horizon ETL (`horizon_profiles.py`) para preservar projetos estruturados (`ProjectRef`) e grupos/laboratórios de pesquisa do campus (`ResearchGroup`), mantendo retrocompatibilidade com a reserva local;
2. Ampliação do `matcher.py` para ranquear também grupos de pesquisa, elevar o teto padrão de docentes para `8` (`RECOMENDACAO_MAX_PROFESSORES`) e extrair os projetos mais aderentes por docente;
3. Enriquecimento sob demanda do documento principal do edital (`edital_enricher.py`) via `document_selection.py` + `pdfplumber` apenas para editais selecionados cuja descrição não traga os detalhes editoriais necessários;
4. Camada de composição editorial híbrida (`editorial.py`) com síntese estruturada via IA (Gemini/Mistral) + validação anti-alucinação + contingência determinística automática (`DeterministicEditorialComposer`) em caso de falha/indisponibilidade;
5. Renderização HTML segura e divisão multiparte limpa por unidade editorial em `message.py`, com marcação atômica por edital em `SentStore` (`recommend_flow.py`).

## Technical Context

**Language/Version**: Python 3.12+  
**Primary Dependencies**: `requests`, `pdfplumber`, `google-genai`, `mistralai`, `python-dotenv`, `pydantic` (todas já presentes em `requirements.txt`; nenhuma nova dependência externa necessária)  
**Storage**: Arquivos JSON locais em `data/output/*.json` (editais abertos) e `registry/` (`horizon_researchers_serra.json`, `embeddings_cache.json`, `recomendacoes_enviadas.json`)  
**Testing**: `pytest` (suíte 100% offline e independente de data, validada com `pytest` e `pytest --fake-date=2030-06-15`)  
**Target Platform**: Linux (GitHub Actions workflow semanal `run_recomendacao_weekly.yml` e execução local via CLI)  
**Project Type**: CLI / batch ETL & recommendation pipeline  
**Performance Goals**: Processar e compor um lote semanal típico (5–20 editais novos) em poucos minutos respeitando os limites de taxa gratuitos do provedor de IA e timeout de 20s por envio ao Telegram  
**Constraints**:
- Limite rígido de 4096 caracteres por mensagem na Telegram Bot API (orçamento de 3900 chars com folga para numeração de partes)
- Rigor factual absoluto (0% de valores, datas, e-mails ou projetos inventados)
- Suíte de testes 100% offline, determinística e independente da data do sistema (`today=` explícito)
- Degradação graciosa: falha em PDF sob demanda ou na síntese por IA não bloqueia o envio (contingência determinística automática)
**Scale/Scope**: ~100 docentes e ~10–30 grupos de pesquisa por campus no Horizon ETL; ~5–20 novos editais recomendados por semana (brasileiros + até 5 Horizon Europe) + lembretes de prazo

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

O arquivo `.specify/memory/constitution.md` ainda contém o template padrão sem princípios customizados ratificados. Aplicamos como gates os princípios operacionais estabelecidos no repositório (`README.md`, `docs/recomendacao_telegram.md` e `docs/etl_architecture.md`):

- [x] **Gate 1 — Testes offline e independentes de data**: Todas as novas funções recebem `today: date` explicitamente, usam injeção de dependência para HTTP/LLM/Telegram e possuem testes unitários offline compatíveis com `pytest --fake-date=2030-06-15`.
- [x] **Gate 2 — Rigor factual e privacidade**: Apenas dados públicos do Horizon ETL e dos editais são utilizados; evidências de docentes e grupos são montadas diretamente dos dados estruturados sem permitir à IA inventar títulos, períodos ou e-mails.
- [x] **Gate 3 — Sem novas dependências desnecessárias**: Reaproveita `requests`, `pdfplumber`, `google-genai`/`mistralai` e `document_selection.py` já existentes.
- [x] **Gate 4 — Resiliência e entrega atômica**: Degradação graciosa em falha de PDF ou IA (contingência determinística) e gravação por edital em `SentStore` somente após todas as partes do edital serem entregues.

*Re-avaliação pós-Phase 1*: Todos os 4 gates permanecem atendidos pelo design em `data-model.md` e `contracts/telegram_editorial_message.md`. Nenhuma violação detectada.

## Project Structure

### Documentation (this feature)

```text
specs/001-rich-telegram-recommendations/
├── plan.md                                  # Este arquivo
├── research.md                              # Decisões técnicas e alternativas (Phase 0)
├── data-model.md                            # Entidades, validações e transições (Phase 1)
├── quickstart.md                            # Roteiro de validação ponta a ponta (Phase 1)
├── contracts/
│   └── telegram_editorial_message.md        # Contrato de formato HTML e interface IEditorialComposer
└── checklists/
    └── requirements.md                      # Checklist de qualidade da spec
```

### Source Code (repository root)

```text
src/
├── components/
│   ├── sources/
│   │   └── document_selection.py            # Reutilizado para seleção do anexo principal (edital + alterações)
│   └── transforms/
│       └── gemini_client.py                 # Referência de padrão de cliente LLM (Gemini/Mistral)
├── recommendation/
│   ├── horizon_profiles.py                  # [MODIFICAR] Adicionar ProjectRef, ResearchGroup e reserva retrocompatível
│   ├── embeddings.py                        # [REUTILIZAR] EmbeddingCache para professores, grupos e editais
│   ├── matcher.py                           # [MODIFICAR] Default 8 docentes, matching de até 3 grupos, projetos relevantes por docente
│   ├── edital_enricher.py                   # [NOVO] Leitura sob demanda do PDF principal quando faltarem detalhes na descrição
│   ├── editorial.py                         # [NOVO] EditorialBrief, SignatureConfig, IEditorialComposer, LLMEditorialComposer e DeterministicEditorialComposer
│   ├── message.py                           # [MODIFICAR] Renderização editorial completa, DeliveryUnit e split multiparte sem truncamento
│   ├── sent_store.py                        # [REUTILIZAR] Persistência de editais enviados
│   └── telegram_client.py                   # [REUTILIZAR] Envio HTML ao Telegram
└── flows/
    └── recommend_flow.py                    # [MODIFICAR] Orquestrar grupos, enricher sob demanda, composer editorial e marcação atômica por edital

tests/
├── test_recommendation_profiles.py          # [MODIFICAR] Cobrir ProjectRef, ResearchGroup e retrocompatibilidade da reserva
├── test_recommendation_matcher.py           # [MODIFICAR] Cobrir teto de 8 docentes, matching de grupos e projetos relevantes
├── test_recommendation_editorial.py         # [NOVO] Cobrir enricher sob demanda, LLMEditorialComposer (mock), contingência determinística, validação factual, renderização, split multiparte e entrega atômica por edital
└── fixtures/
    └── recomendacao/                        # [MODIFICAR/EXPANDIR] Fixtures com projetos/períodos, grupos e edital completo/parcial

docs/
└── recomendacao_telegram.md                 # [MODIFICAR] Documentar novo formato editorial e variáveis de ambiente

.env.example                                 # [MODIFICAR] Documentar novas variáveis de assinatura e limites
```

**Structure Decision**: Projeto único em Python (`src/` + `tests/`), mantendo toda a lógica de recomendação coesa sob `src/recommendation/` e a orquestração em `src/flows/recommend_flow.py`, seguindo rigorosamente o layout já adotado na spec 012.

## Complexity Tracking

Nenhuma violação de constituição ou complexidade injustificada.
