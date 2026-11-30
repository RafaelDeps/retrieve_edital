# Feature Specification: Mensagens Editoriais Ricas de Recomendação no Telegram

**Feature Branch**: `001-rich-telegram-recommendations`

**Created**: 2026-11-30

**Status**: Draft

**Input**: User description: "o sistema ja compara os dados do horizon e coloca em um telegram de recomendaçoes de editais , preciso que ele ao enviar as mensagens resume o edital , cite os professores e coloque as informaçoes que nem no exemplo (Assunto/Subject com valores e destaque, saudação, resumo do edital com linhas/grupos e valores, avaliação de aderência ao campus, levantamento de docentes e grupos no Horizon com projetos/períodos/linhas de atuação, nota de lista aberta, direcionamento prático para a proposta e parcerias, prazos detalhados, chamada para articulação com placeholders, links da chamada/Horizon/dúvidas e assinatura institucional)"

## Clarifications

### Session 2026-11-30

- Q: Quais tipos de editais recomendados no Telegram devem receber o novo formato editorial completo? → A: Todos os novos editais recomendados (brasileiros e Horizon Europe) recebem o formato editorial completo; apenas lembretes de prazo continuam compactos.
- Q: De onde o sistema deve obter detalhes aprofundados do edital (como valores por linha/grupo, prazo de execução e e-mail de dúvidas) quando esses dados não estiverem na descrição resumida já coletada? → A: Usar os dados já coletados e, quando um edital selecionado para recomendação tiver anexo principal disponível e faltar detalhe na descrição, consultar o documento principal sob demanda para enriquecer o resumo.
- Q: Como o sistema deve se comportar se a geração do texto editorial detalhado falhar temporariamente para um edital durante a execução semanal (por exemplo, por indisponibilidade ou limite do serviço de síntese)? → A: Enviar automaticamente uma versão estruturada de contingência (montada diretamente a partir dos fatos coletados do edital e dos docentes/projetos do Horizon, sem depender do serviço de síntese).
- Q: Qual deve ser o limite padrão de docentes e grupos de pesquisa exibidos em cada recomendação editorial? → A: Até 8 docentes e até 3 grupos de pesquisa aderentes (ambos configuráveis).

## User Scenarios & Testing *(mandatory)*

### User Story 1 - Receber recomendação editorial completa e pronta para encaminhamento no Telegram (Priority: P1)

Como gestor de pesquisa do campus (por exemplo, membro da Diretoria de Pesquisa, Pós-Graduação e Extensão), quero que cada novo edital recomendado no grupo do Telegram chegue redigido como uma mensagem editorial completa — com assunto objetivo, resumo do edital, linhas temáticas, lista de docentes e grupos do campus com seus respectivos projetos e linhas de atuação, orientações práticas de articulação, prazos, links e assinatura institucional — para que eu possa compreender rapidamente a oportunidade e encaminhá-la aos professores com o mínimo de edição manual.

**Why this priority**: Este é o valor central solicitado: transformar a notificação atual (lista curta de títulos e tags) em um informe completo e acionável, pronto para mobilizar professores e formar propostas competitivas.

**Independent Test**: Pode ser testado selecionando um edital aberto completo (com valores, linhas temáticas, prazos e contato) e o conjunto de pesquisadores/grupos do campus no observatório, gerando a mensagem de recomendação e verificando que todas as seções estruturadas do modelo editorial estão presentes, fiéis aos dados de origem e prontas para leitura e encaminhamento.

**Acceptance Scenarios**:

1. **Given** um edital aberto elegível com informações de financiamento, linhas/grupos temáticos, prazos e contato, e docentes/grupos aderentes identificados no observatório institucional, **When** o fluxo de recomendação gera a mensagem para envio no Telegram, **Then** a mensagem contém: linha de assunto (`Subject:`) destacando órgão, tema e valores principais; saudação institucional; resumo executivo do edital (órgãos envolvidos, valor global, tipo de recurso, elegibilidade e duração); lista das linhas/grupos temáticos com seus valores; indicação de aderência ao campus com link para o observatório; lista de docentes e grupos com projetos (incluindo períodos) ou linhas de atuação concretas; nota indicando que a lista não é fechada; orientações práticas para composição da proposta; lista de prazos; convite para manifestação de interesse e reunião de articulação com marcadores editáveis (`[data]` e `[data/local/link]`); links úteis (página da chamada, observatório e contato de dúvidas); e assinatura institucional.
2. **Given** um docente identificado como aderente ao edital que coordena ou coordenou projetos relacionados registrados no observatório, **When** a lista de docentes é redigida, **Then** cada item exibe o nome completo do docente, a relação com o(s) projeto(s) (ex.: coordena/coordenou), o título do(s) projeto(s) com o respectivo período (anos de início e fim ou "desde [ano]") e/ou sua linha de atuação concreta ligada ao tema do edital.
3. **Given** que há grupos ou laboratórios de pesquisa do campus no observatório com aderência comprovada ao edital, **When** a lista de competências do campus é composta, **Then** esses grupos/laboratórios também são citados junto à lista de docentes com breve descrição das competências relevantes para a chamada.

---

### User Story 2 - Adaptar a mensagem com fidelidade factual para editais com dados parciais (Priority: P2)

Como gestor de pesquisa, quero que o sistema adapte a estrutura da mensagem quando um edital não trouxer todos os campos do exemplo (como ausência de linhas temáticas, valores não informados, ausência de e-mail de dúvidas ou regime de fluxo contínuo), sem jamais inventar valores, prazos, requisitos ou projetos de docentes, para que eu tenha confiança total ao encaminhar o informe à comunidade acadêmica.

**Why this priority**: Editais variam muito entre agências de fomento (FINEP, FAPES, CNPq, CAPES, CONIF, entre outras). Sem adaptação segura e rigor factual, a mensagem poderia espalhar dados imprecisos ou alucinados para os docentes.

**Independent Test**: Pode ser testado executando a geração de recomendação para um conjunto de editais com diferentes níveis de completude (um sem divisão em linhas, um de fluxo contínuo sem prazo fixo, um sem valores financeiros e um com docente sem projetos cadastrados) e validando que nenhuma informação inexistente foi criada e que as seções ausentes são omitidas ou adaptadas de forma natural.

**Acceptance Scenarios**:

1. **Given** um edital que não possui subdivisão em linhas ou grupos temáticos, **When** a mensagem editorial é gerada, **Then** o resumo executivo apresenta o escopo geral da chamada sem criar uma lista artificial de linhas/grupos.
2. **Given** um edital de fluxo contínuo (sem data fixa de encerramento), **When** a seção de prazos é gerada, **Then** o sistema informa claramente que a chamada opera em fluxo contínuo, sem fabricar datas de submissão.
3. **Given** um edital que não divulga valores financeiros ou e-mail específico para dúvidas, **When** a mensagem é gerada, **Then** a linha de assunto e o corpo destacam o tema e o público-alvo sem inventar montantes, e a linha de contato de dúvidas do órgão é omitida.
4. **Given** um docente aderente que possui produção acadêmica, área de atuação ou vínculo a grupo no observatório, mas nenhum projeto cadastrado no tema, **When** seu nome é incluído na lista, **Then** a justificativa cita apenas sua área de atuação, produção ou grupo efetivamente registrado, sem atribuir coordenação de projeto inexistente.

---

### User Story 3 - Garantir legibilidade e entrega íntegra de recomendações extensas no Telegram (Priority: P3)

Como membro do grupo de recomendações no Telegram, quero que cada edital recomendado seja entregue de forma organizada e legível mesmo quando o texto editorial ultrapassar o limite de tamanho de uma única mensagem, sem quebras abruptas no meio de frases ou listas e sem duplicação de editais já enviados.

**Why this priority**: Mensagens editoriais detalhadas tendem a ser significativamente mais longas do que o formato resumido anterior; quebras mal feitas ou entregas incompletas prejudicam diretamente a leitura e o uso do texto pronto para encaminhamento.

**Independent Test**: Pode ser testado gerando uma recomendação cujo texto ultrapasse o limite de caracteres por mensagem do canal e verificando que o conteúdo é dividido em limites de parágrafo/seção com indicação de continuação, mantendo o registro de envio apenas após a confirmação de entrega de todas as partes.

**Acceptance Scenarios**:

1. **Given** uma recomendação editorial cujo tamanho excede o limite máximo de caracteres de uma única mensagem do Telegram, **When** o sistema prepara o envio, **Then** o texto é dividido em múltiplas mensagens sequenciais e numeradas, preservando parágrafos, itens de lista e links inteiros sem truncar palavras ou URLs.
2. **Given** múltiplos editais novos elegíveis na mesma execução semanal, **When** o sistema envia as recomendações ao grupo, **Then** cada edital é apresentado como uma unidade editorial independente (em vez de misturar dois editais na mesma mensagem), facilitando copiar e encaminhar individualmente cada oportunidade.
3. **Given** uma falha de entrega em qualquer parte de uma recomendação multiparte, **When** o envio é interrompido, **Then** o edital afetado não é marcado como enviado e permanece elegível para nova tentativa na execução seguinte.

---

### Edge Cases

- **Edital sem evidência suficiente de docentes ou grupos no campus**: o edital não deve gerar indicações artificiais de professores; deve seguir a regra de elegibilidade do sistema de recomendação (não recomendar sem aderência comprovada, ou somente recomendar quando houver ao menos um docente ou grupo com evidência concreta).
- **Muitos docentes aderentes ao mesmo edital**: quando mais docentes do que o limite configurado tiverem aderência, o sistema deve priorizar os de maior aderência e evidência mais recente/relevante, mantendo a nota de que a lista não é fechada e que outros colegas são bem-vindos.
- **Edital com múltiplos marcos no cronograma** (ex.: cadastro institucional, envio de proposta, divulgação de resultado): a seção de prazos deve listar os marcos relevantes em ordem cronológica, incluindo horários quando presentes no edital.
- **Informações de assinatura institucional ausentes ou parcialmente configuradas**: o sistema deve omitir campos vazios da assinatura sem exibir valores nulos, placeholders quebrados ou interromper o envio da recomendação.
- **Nomes de projetos muito longos ou com caracteres especiais**: a formatação da mensagem deve permanecer válida no Telegram, sem quebrar marcações de texto, listas ou links.
- **Lembretes de editais já recomendados próximos do encerramento**: devem continuar sendo enviados de forma concisa, sem reenviar o texto editorial completo já publicado anteriormente.
- **Indisponibilidade temporária do serviço de síntese editorial**: caso a redação editorial enriquecida falhe para um edital, o sistema deve montar e enviar automaticamente uma versão estruturada de contingência contendo os fatos já coletados do edital, os docentes/grupos aderentes com seus projetos ou áreas do observatório, os prazos, os links e a assinatura institucional, sem perder a oportunidade nem interromper os demais editais do lote.

## Requirements *(mandatory)*

### Functional Requirements

- **FR-001**: O sistema MUST gerar, para cada novo edital recomendado no Telegram (incluindo chamadas brasileiras e chamadas do Horizon Europe, mantendo apenas os lembretes de prazo em formato compacto), uma mensagem editorial estruturada seguindo o modelo de informe pronto para encaminhamento, contendo: linha de assunto (`Subject:`), saudação, resumo executivo do edital, avaliação de aderência ao campus, lista de docentes e grupos identificados no observatório institucional, nota de abertura para outros interessados, direcionamento prático para a proposta, cronograma de prazos, chamada para articulação interna, links/contatos úteis e assinatura institucional.
- **FR-002**: A linha de assunto (`Subject:`) MUST sintetizar o órgão de fomento, o tema central do edital e, quando disponíveis no edital, os valores financeiros de destaque (valor global e/ou faixa por projeto).
- **FR-003**: O resumo executivo MUST apresentar, sempre que presentes nos dados do edital: órgão financiador e parceiros, título oficial da chamada, volume total de recursos, natureza do recurso (ex.: não reembolsável/reembolsável), público elegível (ex.: ICTs, empresas, startups) e prazo máximo de execução dos projetos.
- **FR-004**: Quando o edital possuir subdivisões em linhas, grupos ou eixos temáticos, o sistema MUST listá-los de forma estruturada com seus respectivos títulos e faixas ou montantes financeiros (quando informados).
- **FR-005**: A seção de aderência ao campus MUST indicar qual(is) linha(s) ou tema(s) do edital representam oportunidade para o campus, referenciar o observatório de pesquisa institucional com seu link público e listar os docentes identificados com evidência concreta de aderência.
- **FR-006**: Para cada docente listado, o sistema MUST apresentar o nome completo acompanhado de justificativa baseada exclusivamente em dados reais do observatório, priorizando projetos coordenados ou participados relevantes ao edital (com indicação de papel e período de vigência) e complementando com linhas de atuação, produções ou ferramentas desenvolvidas quando aplicável.
- **FR-007**: Quando houver grupos ou laboratórios de pesquisa do campus registrados no observatório com aderência comprovada ao edital, o sistema MUST incluí-los na lista de competências identificadas com um resumo de suas áreas de atuação relacionadas.
- **FR-008**: O sistema MUST incluir, após a lista de docentes e grupos, uma nota informando que a lista não é fechada e convidando outros colegas com experiência nas áreas relacionadas ao edital a participarem.
- **FR-009**: O sistema MUST incluir um parágrafo de direcionamento prático resumindo como as competências identificadas se conectam aos objetivos do edital e destacando eventuais exigências relevantes presentes no documento (como necessidade de parcerias externas, hospitais, empresas, cofinanciamento ou porte mínimo de proposta/equipe), sem inventar exigências ausentes na fonte.
- **FR-010**: O sistema MUST apresentar a seção de prazos com todos os marcos de submissão e etapas intermediárias disponíveis no edital (incluindo datas e horários quando existirem), ou indicar explicitamente regime de fluxo contínuo quando não houver prazo fixo de encerramento.
- **FR-011**: O sistema MUST incluir uma chamada para ação convidando interessados a se manifestarem e informando sobre reunião de articulação, preservando marcadores editáveis (`[data]` e `[data/local/link]`) para preenchimento pelo gestor antes do encaminhamento.
- **FR-012**: O sistema MUST incluir ao final da mensagem os links úteis disponíveis: página oficial da chamada, link do observatório institucional e contato/e-mail de dúvidas do órgão de fomento (este último apenas quando constar no edital).
- **FR-013**: O sistema MUST permitir configurar os dados da assinatura institucional (nome do responsável, setor/diretoria, campus e e-mail institucional) utilizados no fechamento da mensagem.
- **FR-014**: O sistema MUST respeitar rigor factual absoluto: nenhuma informação financeira, prazo, exigência de parceria, e-mail de contato ou projeto/produção de docente pode ser fabricada caso não conste nos dados do edital ou do observatório; seções ou campos sem dados disponíveis devem ser omitidos ou adaptados de maneira natural.
- **FR-015**: O sistema MUST enviar cada edital recomendado como uma unidade editorial separada e, caso o texto ultrapasse o limite de caracteres de uma mensagem do Telegram, dividi-lo de forma limpa em limites de parágrafo ou item de lista com numeração de partes, registrando o edital como enviado somente após a entrega bem-sucedida de todas as suas partes.
- **FR-016**: O sistema MUST permitir configurar os limites máximos de docentes e de grupos de pesquisa exibidos por recomendação editorial, adotando como padrão até 8 docentes e até 3 grupos de pesquisa aderentes (ordenados por relevância e evidência concreta).
- **FR-017**: Quando um edital selecionado para recomendação não trouxer na descrição já coletada os detalhes necessários para o resumo editorial (como valores financeiros, linhas/grupos, duração máxima ou e-mail de dúvidas) e possuir anexo principal disponível, o sistema MUST consultar sob demanda o documento principal do edital para enriquecer o resumo; caso o documento esteja indisponível ou ilegível, o sistema MUST prosseguir usando apenas os dados já coletados sem bloquear o envio.
- **FR-018**: Caso a etapa de redação editorial enriquecida falhe ou fique indisponível para um edital, o sistema MUST gerar automaticamente uma mensagem estruturada de contingência utilizando diretamente os dados já coletados do edital e as evidências de docentes e grupos do observatório, preservando as seções essenciais (assunto, resumo disponível, docentes/grupos, prazos, chamada para ação, links e assinatura) e seguindo normalmente com o envio.

### Key Entities *(include if feature involves data)*

- **Recomendação Editorial de Edital**: Documento completo pronto para leitura e encaminhamento gerado para um único edital recomendado, composto por assunto, saudação, resumo executivo, linhas temáticas, análise de aderência ao campus, lista de competências (docentes e grupos), direcionamento prático, prazos, chamada para ação, links úteis e assinatura.
- **Resumo Estruturado do Edital**: Conjunto de fatos verificáveis extraídos do edital (título, órgãos/parceiros, valores globais e por proposta, natureza do recurso, elegibilidade, duração, linhas/grupos temáticos, requisitos de parceria, marcos do cronograma, página oficial e contato de dúvidas).
- **Evidência de Aderência (Docente ou Grupo)**: Registro verificável obtido do observatório institucional associando um docente ou grupo de pesquisa ao edital, contendo nome, projetos relevantes (título, papel e período), linhas de atuação, produções ou competências técnicas diretamente relacionadas ao tema.
- **Perfil de Assinatura Institucional**: Configuração reutilizável com os dados do remetente institucional (nome, cargo/diretoria, campus e e-mail) e o link público do observatório de pesquisa.

## Success Criteria *(mandatory)*

### Measurable Outcomes

- **SC-001**: 100% das mensagens de novos editais recomendados enviadas ao Telegram contêm todas as seções aplicáveis do modelo editorial (assunto, saudação, resumo, aderência ao campus, docentes/grupos com evidências, nota de lista aberta, direcionamento prático, prazos, chamada para ação, links e assinatura) conforme os dados disponíveis no edital.
- **SC-002**: 0% das mensagens enviadas contêm valores financeiros, datas, e-mails de contato, exigências ou títulos/períodos de projetos que não existam nos dados de origem do edital ou do observatório institucional (verificável por auditoria amostral das mensagens geradas).
- **SC-003**: Gestores de pesquisa conseguem preparar e encaminhar um informe de edital aos docentes em menos de 2 minutos a partir da mensagem recebida no Telegram, precisando editar apenas os marcadores de articulação interna (`[data]` e `[data/local/link]`).
- **SC-004**: 100% dos docentes citados em cada recomendação apresentam ao menos uma evidência concreta (projeto com título/período, produção ou linha de atuação registrada no observatório) diretamente relacionada ao tema do edital.
- **SC-005**: 100% das recomendações que excedem o limite de caracteres de uma única mensagem do Telegram são entregues integralmente sem truncamento de palavras, itens de lista ou URLs, e sem duplicação em execuções subsequentes.

## Assumptions

- **Idioma e tom**: As mensagens editoriais são redigidas em português do Brasil, em tom institucional, claro e acolhedor, prontas para serem copiadas e encaminhadas por e-mail ou outros canais internos pela diretoria de pesquisa do campus.
- **Escopo de aplicação**: O novo formato editorial aplica-se a todos os novos editais recomendados na rotina de recomendações (tanto chamadas brasileiras quanto chamadas do Horizon Europe); apenas os lembretes de editais já recomendados próximos do prazo continuam em formato compacto para evitar repetição excessiva no grupo.
- **Fontes de dados existentes**: A funcionalidade reutiliza os dados de editais já coletados e enriquecidos pelo sistema e os dados públicos de docentes, projetos e grupos provenientes do observatório institucional (Horizon), recorrendo à leitura sob demanda do documento principal do edital apenas para os editais selecionados na recomendação quando faltarem detalhes na descrição coletada.
- **Limite de docentes e grupos**: O limite padrão por edital é de até 8 docentes e até 3 grupos de pesquisa aderentes (ambos configuráveis), exibindo apenas quem atender aos critérios de aderência e evidência concreta.
- **Marcadores de articulação**: Os campos `[data]` e `[data/local/link]` na chamada para ação são mantidos propositalmente como marcadores editáveis para que o gestor preencha sua própria agenda antes de encaminhar o texto aos professores.
- **Assinatura configurável**: Os dados da assinatura institucional (ex.: nome do diretor, diretoria/campus e e-mail) são configuráveis por ambiente/instância, permitindo uso em diferentes campi ou troca de gestão sem alterar o conteúdo do produto.
- **Modo prévia**: A prévia local (sem envio real ao Telegram) continua disponível para revisão e validação do texto editorial antes da publicação no grupo.
