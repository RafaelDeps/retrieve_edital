# Data Model: Mensagens Editoriais Ricas de Recomendação no Telegram

**Feature**: `001-rich-telegram-recommendations`  
**Date**: 2026-11-30

## Entidades de Entrada (Horizon ETL)

### `ProjectRef` (novo, em `src/recommendation/horizon_profiles.py`)
Representa um projeto/iniciativa vinculado a um docente no Horizon ETL com metadados temporais e papel.

| Campo | Tipo | Obrigatório | Descrição / Regra |
|-------|------|-------------|-------------------|
| `titulo` | `str` | Sim | Título normalizado (`fix_text`) do projeto |
| `papel` | `str` | Não | Ex.: `"coordena"`, `"coordenou"`, `"participa"` ou `""` quando não informado no Horizon |
| `ano_inicio` | `Optional[int]` | Não | Ano de início do projeto (ex.: `2025`) |
| `ano_fim` | `Optional[int]` | Não | Ano de encerramento (ex.: `2028`); `None` indica em andamento |
| `descricao` | `str` | Não | Descrição curta (limitada a `DESCRIPTION_CHARS`) usada para evidência |
| `temas` | `List[str]` | Não | Áreas do conhecimento associadas ao projeto |

**Regras de formatação de período e papel**:
- Se `ano_inicio` e `ano_fim` existem: `"(2025–2028)"` (ou `"(2025)"` se iguais).
- Se apenas `ano_inicio` existe: `"(desde 2025)"`.
- Se `papel` indica coordenação: usa `"coordena"` se `ano_fim is None` ou `ano_fim >= today.year`, e `"coordenou"` se `ano_fim < today.year`.
- Se `papel` não está informado: usa `"atua em"` / `"participou de"` de forma factual, sem presumir coordenação.

### `Professor` (estendido em `src/recommendation/horizon_profiles.py`)
Mantém todos os campos existentes (`nome`, `campus`, `titulacao`, `curso_titulacao`, `tem_lattes`, `itens`, `texto`, `hash`, `temas`, `tipos_itens`) e adiciona:

| Campo | Tipo | Obrigatório | Descrição / Regra |
|-------|------|-------------|-------------------|
| `projetos` | `List[ProjectRef]` | Não (default `[]`) | Projetos estruturados com período e papel, ordenados do mais recente para o mais antigo |
| `resumo` | `str` | Não (default `""`) | Resumo curto do perfil (até 400 chars) para apoio factual quando não houver projeto aderente |

**Compatibilidade retroativa**: `_load_reserve()` aceita reservas antigas sem `projetos`/`resumo` preenchendo defaults vazios.

### `ResearchGroup` (novo, em `src/recommendation/horizon_profiles.py`)
Representa um grupo/laboratório de pesquisa do campus extraído de `research_groups_canonical.json`.

| Campo | Tipo | Obrigatório | Descrição / Regra |
|-------|------|-------------|-------------------|
| `nome` | `str` | Sim | Nome completo do grupo/laboratório |
| `sigla` | `str` | Não | Sigla/nome curto quando disponível (ex.: `"LEDS"`) |
| `campus` | `str` | Sim | Campus ao qual pertence |
| `descricao` | `str` | Não | Descrição das linhas e competências do grupo |
| `temas` | `List[str]` | Não | Áreas do conhecimento / tags do grupo |
| `texto` | `str` | Sim | Texto consolidado para geração de embedding |
| `hash` | `str` | Sim | SHA-256 de `texto` para cache de embeddings |

**Persistência na reserva**: salvo na chave opcional `"grupos"` de `registry/horizon_researchers_serra.json`.

---

## Entidades de Matching e Recomendação

### `GroupIndicacao` (novo, em `src/recommendation/matcher.py`)
| Campo | Tipo | Descrição |
|-------|------|-----------|
| `grupo` | `ResearchGroup` | Grupo de pesquisa aderente |
| `score` | `float` | Score de semelhança ajustado/bruto |
| `evidencia` | `str` | Resumo curto das áreas/competências em comum com o edital |

### `Indicacao` (estendido em `src/recommendation/matcher.py`)
Mantém `professor`, `score`, `motivo`, `aviso` e adiciona:
| Campo | Tipo | Descrição |
|-------|------|-----------|
| `projetos_relevantes` | `List[ProjectRef]` | Até 2 projetos reais do docente com maior sobreposição lexical ao edital |
| `temas_em_comum` | `List[str]` | Tags/áreas do conhecimento do docente em comum com o edital |

### `Recomendacao` (estendido em `src/recommendation/matcher.py`)
Mantém `edital`, `indicacoes`, `limite` e adiciona:
| Campo | Tipo | Descrição |
|-------|------|-----------|
| `grupos` | `List[GroupIndicacao]` | Até `RECOMENDACAO_MAX_GRUPOS` (padrão 3) grupos aderentes ordenados por relevância |

**Regra de emissão**: uma `Recomendacao` é emitida quando houver ao menos um docente ou um grupo de pesquisa aderente com evidência concreta (`bool(indicacoes or grupos)`).

---

## Entidades de Síntese Editorial e Entrega

### `ThematicLine` (novo, em `src/recommendation/editorial.py`)
| Campo | Tipo | Descrição |
|-------|------|-----------|
| `titulo` | `str` | Nome da linha/grupo/eixo temático (ex.: `"Grupo 3 – Inteligência artificial..."`) |
| `detalhes` | `str` | Valores globais, faixa por proposta ou escopo, somente se presentes na fonte |

### `DeadlineItem` (novo, em `src/recommendation/editorial.py`)
| Campo | Tipo | Descrição |
|-------|------|-----------|
| `data_hora` | `str` | Data formatada (`dd/mm/aaaa`) e horário quando disponível (ex.: `"04/03/2027, às 18h"`) |
| `evento` | `str` | Descrição do marco (ex.: `"submissão das propostas"`) |

### `EditorialBrief` (novo, em `src/recommendation/editorial.py`)
Objeto intermediário produzido pelo `IEditorialComposer` (via IA ou contingência determinística) e consumido pelo renderizador de Telegram.

| Campo | Tipo | Obrigatório | Regra de Validação |
|-------|------|-------------|--------------------|
| `subject` | `str` | Sim | Resumo de 1 linha (órgão, tema e valores quando existirem); sem prefixo `"Subject:"` duplicado |
| `resumo_executivo` | `str` | Sim | 1 parágrafo objetivo com órgãos, título, valores, tipo de recurso, elegibilidade e duração (somente fatos da fonte) |
| `linhas` | `List[ThematicLine]` | Não | Preenchido apenas se o edital tiver subdivisões reais em linhas/grupos |
| `aderencia_campus` | `str` | Sim | 1 parágrafo situando qual linha/tema do edital representa oportunidade para o campus |
| `direcionamento_pratico` | `str` | Não | Orientações práticas de direcionamento e exigências reais de parceria/porte presentes no edital |
| `prazos` | `List[DeadlineItem]` | Não | Marcos cronológicos do edital; vazio implica uso de `fluxo_continuo` ou fallback do cronograma |
| `fluxo_continuo` | `bool` | Sim | `True` quando o edital operar em fluxo contínuo sem prazo fixo |
| `email_duvidas` | `str` | Não | E-mail oficial de dúvidas extraído do edital (validado por presença literal no texto de origem) |
| `areas_relacionadas` | `List[str]` | Não | Áreas/temas para a nota de lista aberta; derivado de `elegibilidade.areas_conhecimento` / `tags` do edital (fallback: `"áreas relacionadas à chamada"`) |
| `origem_sintese` | `str` | Sim | `"ia"` ou `"contingencia"` (para observabilidade e logs) |

### `SignatureConfig` (novo, em `src/recommendation/editorial.py`)
| Campo | Env Var | Padrão |
|-------|---------|--------|
| `nome` | `RECOMENDACAO_ASSINATURA_NOME` | `"Paulo Sérgio dos Santos Júnior"` |
| `setor` | `RECOMENDACAO_ASSINATURA_SETOR` | `"Diretoria de Pesquisa, Pós-Graduação e Extensão – Campus Serra"` |
| `email` | `RECOMENDACAO_ASSINATURA_EMAIL` | `"dppge.serra@ifes.edu.br"` |
| `horizon_url` | `RECOMENDACAO_HORIZON_URL` | `"https://ifesserra-lab.github.io/horizon/"` |

### `DeliveryUnit` (novo, em `src/recommendation/message.py`)
Representa uma unidade lógica de envio ao Telegram (um edital editorial, o cabeçalho semanal ou o bloco de lembretes).

| Campo | Tipo | Descrição |
|-------|------|-----------|
| `kind` | `str` | `"header"`, `"edital"` ou `"reminder"` |
| `edital_link` | `Optional[str]` | Link único do edital (presente apenas quando `kind == "edital"`) |
| `edital_nome` | `Optional[str]` | Nome do edital para gravação no `SentStore` |
| `parts` | `List[str]` | 1 ou mais mensagens prontas para envio (cada uma ≤ 3900 chars em HTML válido) |

**Transição de estado (entrega atômica por edital)**:
1. `pending` → todas as `parts` de uma `DeliveryUnit(kind="edital")` são enviadas em sequência ao Telegram.
2. Se todas as `parts` forem aceitas → `SentStore.mark_sent([(edital_link, edital_nome)], today)` grava imediatamente no disco (`sent`).
3. Se qualquer `part` falhar (`TelegramError`) → o edital **não** é marcado em `SentStore` (`pending`), mantendo elegibilidade para a próxima execução, sem duplicar editais anteriores já marcados.
