# Research: Mensagens Editoriais Ricas de Recomendação no Telegram

**Feature**: `001-rich-telegram-recommendations`  
**Date**: 2026-11-30

## 1. Aproveitamento dos dados do Horizon ETL (projetos, períodos, papel e grupos de pesquisa)

- **Decision**: Estender `src/recommendation/horizon_profiles.py` para extrair e preservar metadados estruturados de projetos (`ProjectRef`: título, papel/coordenação quando disponível, ano de início, ano de fim e resumo curto) em cada `Professor`, além de construir uma lista de `ResearchGroup` do campus a partir de `research_groups_canonical.json` (já baixado no mesmo `.zip` do Horizon ETL) com nome, sigla, descrição, áreas do conhecimento e texto de perfil para matching. Persistir ambos na cópia de reserva em `registry/horizon_researchers_serra.json` com compatibilidade retroativa para reservas antigas sem esses campos.
- **Rationale**: Hoje `horizon_profiles.py` já baixa `researchers_only_canonical.json`, `initiatives_canonical.json` e `research_groups_canonical.json`, mas achata projetos e grupos em listas de strings (`itens`) perdendo datas (`start_year`/`end_year`), papel e entidades independentes de grupos/laboratórios (ex.: LEDS). Preservar esses dados no carregamento evita chamadas extras de rede e garante que todas as citações de docentes e grupos tenham evidência factual verificável (FR-006, FR-007, FR-014).
- **Alternatives considered**:
  - *Extrair projetos e datas apenas do texto livre `resume`*: rejeitado por ser frágil, incompleto e propenso a erros de parsing.
  - *Consultar a API/site do Horizon em tempo de execução por professor*: rejeitado por adicionar latência, acoplamento externo e quebrar a resiliência offline da reserva semanal.

## 2. Matching de grupos de pesquisa do campus junto aos docentes

- **Decision**: Reutilizar o mesmo pipeline de embeddings e evidência léxica (`EmbeddingCache` + `matcher.py`) para ranquear os `ResearchGroup` do campus contra cada edital recomendado, selecionando até `RECOMENDACAO_MAX_GRUPOS` (padrão `3`) grupos que atendam ao critério de semelhança mínima e evidência concreta (tags/descrição em comum com o edital), além de elevar o padrão de `RECOMENDACAO_MAX_PROFESSORES` de `5` para `8`.
- **Rationale**: Mantém um único mecanismo determinístico e testável de relevância (sem alucinar grupos), aproveita o cache de embeddings existente (`registry/embeddings_cache.json`) com custo marginal desprezível (~10–20 grupos no campus) e atende diretamente FR-007 e FR-016.
- **Alternatives considered**:
  - *Pedir ao LLM para escolher grupos a partir da lista inteira do campus*: rejeitado por risco de alucinação, maior custo de tokens e perda de determinismo nos testes offline.
  - *Incluir todos os grupos dos professores indicados sem filtro*: rejeitado porque um professor pode pertencer a grupos sem relação com o edital específico.

## 3. Enriquecimento sob demanda do documento principal do edital (FR-017)

- **Decision**: Criar um módulo dedicado (`src/recommendation/edital_enricher.py`) que avalia se o edital selecionado para recomendação já possui detalhes editoriais suficientes em `descrição` + `cronograma` + `tags`. Quando faltarem detalhes relevantes (ex.: valores financeiros/linhas temáticas, prazo de execução ou e-mail de dúvidas) e houver anexos PDF, reutiliza `src/components/sources/document_selection.py` para escolher o documento principal (edital/regulamento + rerratificações), baixa o PDF com timeout curto e extrai texto via `pdfplumber` (já presente em `requirements.txt`, limitado a um teto de caracteres seguro). Em qualquer falha de rede/PDF, registra aviso e segue normalmente apenas com os metadados já coletados.
- **Rationale**: Evita encarecer a coleta diária de centenas de editais (lê PDF apenas para os poucos editais efetivamente recomendados na semana), reutiliza bibliotecas e regras de seleção de anexos já testadas no repositório e cumpre integralmente a decisão da Clarificação Q2.
- **Alternatives considered**:
  - *Reprocessar todos os editais abertos na ingestão diária*: descartado na clarificação (Q2 = B) por custo de IA/tempo desnecessário para editais que nunca serão recomendados.
  - *Usar Playwright para renderizar a página da chamada*: rejeitado por ser pesado e desnecessário quando o PDF oficial já está listado em `anexos`.

## 4. Redação editorial híbrida (síntese estruturada + renderização determinística + contingência)

- **Decision**: Separar a geração da mensagem editorial em duas camadas explícitas:
  1. **Síntese editorial estruturada (`EditorialComposer`)**: recebe os fatos verificados do edital (incluindo texto extraído sob demanda do PDF quando disponível) e os dados estruturados dos docentes/grupos selecionados, e solicita ao provedor de IA configurado (Gemini por padrão via `google-genai`, compatível com `LLM_PROVIDER`) um objeto JSON estruturado (`EditorialBrief`) contendo: assunto (`subject`), resumo executivo, linhas/grupos temáticos com valores, parágrafo de aderência ao campus, parágrafo de direcionamento prático/parcerias, prazos detalhados e e-mail de dúvidas (apenas se presente na fonte). Os itens de docentes e grupos são compostos diretamente a partir dos dados estruturados do Horizon (com seleção determinística dos projetos mais aderentes ao edital), impedindo que a IA invente títulos, períodos ou papéis.
  2. **Renderizador determinístico de Telegram (`message.py`)**: formata o `EditorialBrief` + evidências de docentes/grupos + nota de lista aberta + chamada para articulação (`[data]` e `[data/local/link]`) + links úteis + assinatura institucional configurável em HTML seguro para o Telegram.
  3. **Contingência automática (`DeterministicEditorialComposer`, FR-018)**: se não houver chave de IA ou se a chamada falhar/estourar cota, monta um `EditorialBrief` determinístico diretamente dos campos do edital (`nome`, `orgão_fomento`, `descrição`, `cronograma`, `modalidade`, `tags`, `elegibilidade`, e-mail detectado por padrão na descrição) e passa pelo mesmo renderizador.
- **Rationale**: Garante consistência estrutural 100% aderente ao exemplo do usuário, elimina risco de quebra de tags HTML do Telegram, protege contra alucinação em nomes/projetos/datas de professores (SC-002, SC-004), permite testes unitários 100% offline e entrega degradação graciosa sem perder oportunidades (FR-018).
- **Alternatives considered**:
  - *Pedir ao LLM para gerar diretamente o HTML final inteiro do Telegram*: rejeitado por alto risco de HTML inválido no Telegram, omissão de seções obrigatórias, alteração dos marcadores `[data]`/`[data/local/link]` ou invenção de projetos de docentes.
  - *Template 100% fixo sem IA*: rejeitado porque não conseguiria sintetizar linhas/grupos temáticos a partir de texto corrido do edital nem redigir o direcionamento prático conectando as competências do campus aos objetivos da chamada.

## 5. Divisão multiparte por unidade editorial e marcação atômica de envio (FR-015)

- **Decision**: Alterar o despacho em `src/flows/recommend_flow.py` e `src/recommendation/message.py` para enviar:
  1. Um cabeçalho semanal curto de abertura (ou aviso de semana sem novidades);
  2. Cada novo edital recomendado (brasileiro ou Horizon Europe) como uma **unidade editorial independente**, dividida em partes de até `3900` caracteres apenas em quebras de parágrafo ou item de lista (com numeração `(Parte i/N)` quando `N > 1`), nunca misturando dois editais na mesma mensagem nem truncando palavras/links;
  3. Um bloco compacto final para lembretes de editais já recomendados próximos do prazo.
  A persistência em `SentStore` passa a registrar cada edital imediatamente após a entrega bem-sucedida de **todas** as partes daquele edital (em vez de um único `mark_sent` ao final do lote), garantindo que falha em uma parte impeça marcar aquele edital sem reenviar editais anteriores já entregues com sucesso.
- **Rationale**: Facilita copiar e encaminhar cada edital individualmente no Telegram, evita reenvio duplicado em caso de falha no meio do lote e satisfaz integralmente US3 e FR-015.
- **Alternatives considered**:
  - *Agrupar vários editais editoriais na mesma mensagem até atingir 3900 caracteres*: rejeitado por violar US3 Cenário 2 e dificultar o encaminhamento individual.
  - *Cortar linhas do fim com `_shrink` quando exceder 3900 caracteres*: rejeitado por causar perda de docentes/links/assinatura; a divisão multiparte preserva 100% do conteúdo.

## 6. Configuração da assinatura institucional e parâmetros

- **Decision**: Introduzir `SignatureConfig` carregado via variáveis de ambiente opcionais (documentadas em `.env.example` e `docs/recomendacao_telegram.md`), com os valores do exemplo do Campus Serra como padrão quando a variável estiver ausente e suporte a desabilitar/limpar campos definindo string vazia:
  - `RECOMENDACAO_ASSINATURA_NOME` (padrão: `"Paulo Sérgio dos Santos Júnior"`)
  - `RECOMENDACAO_ASSINATURA_SETOR` (padrão: `"Diretoria de Pesquisa, Pós-Graduação e Extensão – Campus Serra"`)
  - `RECOMENDACAO_ASSINATURA_EMAIL` (padrão: `"dppge.serra@ifes.edu.br"`)
  - `RECOMENDACAO_HORIZON_URL` (padrão: `"https://ifesserra-lab.github.io/horizon/"`)
  - `RECOMENDACAO_MAX_PROFESSORES` (novo padrão: `8`)
  - `RECOMENDACAO_MAX_GRUPOS` (padrão: `3`)
- **Rationale**: Permite uso imediato no Campus Serra reproduzindo fielmente o modelo solicitado, ao mesmo tempo em que permite customização por campus ou troca de gestão sem alterar código (FR-013, FR-016).
- **Alternatives considered**:
  - *Deixar a assinatura em branco por padrão*: rejeitado porque exigiria configuração manual adicional para o caso de uso principal já definido no prompt.
