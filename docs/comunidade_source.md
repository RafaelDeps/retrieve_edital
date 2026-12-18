# Source: indicações da comunidade (spec 009)

O portal tem uma página "Contribua" e um formulário de issue
(`portal_edital/.github/ISSUE_TEMPLATE/indicar-edital.yml`; portal#10) para indicar um edital que
ainda não aparece no portal. A indicação vira uma issue em `RafaelDeps/portal_edital`, com título
`[Indicação] …` e seções fixas: link oficial, órgão, prazo e observações.

O fluxo `ingest_comunidade_flow` (fonte `ComunidadeSource`, `fonte_key: "comunidade"`) roda na
execução diária e lê essas indicações.

## O que acontece com cada indicação

| Situação | Resultado | Resposta na issue |
|---|---|---|
| sem link válido | não lida | ❌ Não publicado: link inválido |
| link já publicado ou arquivado, ou em qualquer índice de processados | não lida | ✅ Já está no portal |
| link que a fonte já resolveu (processados ou recusados de `comunidade`) | ignorada | — |
| além do teto (`COMUNIDADE_MAX_POR_EXECUCAO`, padrão 10) | fica para a próxima execução | — |
| link fora do ar | recusa de 3 dias | ❌ Não publicado: link inacessível |
| título ou texto com termo de outro assunto | recusa **sem IA** | ❌ Não publicado: fora do tema: concurso público (…) |
| IA diz que não é fomento | recusa | ❌ Não publicado: fora do tema: <motivo da IA> |
| regras de publicação recusam (prazo vencido, não é edital) | recusa | ❌ Não publicado: <motivo> |
| erro inesperado na leitura | recusa de 3 dias (spec 007) | ❌ Não publicado por enquanto… (não fecha) |
| IA indisponível | adiada (spec 004) | — |
| publicada | `data/output/` | ✅ Publicado no portal: <nome> |

- **Filtro sem IA** (`src/components/transforms/theme_filter.py`): concurso público, licitação,
  pregão eletrônico ou presencial, leilão, processo seletivo para contratação, vaga de estágio,
  seleção de estagiários e cargo efetivo. "Processo seletivo" sozinho **não** barra, porque seleção
  de bolsistas é fomento.
- **Filtro da IA**: com `check_theme`, a extração também responde
  `"tema": {"e_fomento", "motivo"}`. Desde 10/12/2026 (spec 015) a referência é o que o portal já
  publica pelas fontes próprias: além de fomento, valem chamadas de publicação acadêmica, eventos,
  formação de docentes e pesquisadores e seleções de instituições de pesquisa, ensino e inovação;
  concurso, licitação, emprego/estágio e assuntos fora do meio acadêmico são recusados (antes, só
  fomento passava). O prompt das outras fontes não muda.
- **Dados do documento**: o órgão e o prazo do formulário são só reserva. O prazo vira o evento
  "Encerramento (prazo informado na indicação)" quando o documento não traz prazo.
- **Saída**: tag `indicação da comunidade` e `fonte_key: "comunidade"`.

## Leitura pelo documento principal (spec 016)

Quando o link (da indicação ou de uma fonte da comunidade) é a **página** do edital, e não o documento:

1. o coletor guarda o HTML da página (seguindo o meta refresh) e lista os documentos do **conteúdo**
   (`.pdf`, `.doc`, `.docx`, `.odt`), sem os do menu, cabeçalho e rodapé;
2. escolhe o edital e as alterações com as mesmas regras das fontes próprias (spec 010): documento de
   apoio (resultado, manual, formulário, termo, carta…) nunca vira o edital;
3. lê o PDF do edital e até `MAX_ALTERACOES_POR_EDITAL` (3) alterações, junto do texto da página, numa
   chamada só da IA; PDF escaneado vai para a leitura como imagem (spec 013);
4. todos os documentos do conteúdo entram em `anexos`.

Volta para o texto da página, como antes, quando: não há PDF de edital; o PDF não abre ou não tem
texto; ou a página tem mais de 3 PDFs de edital (é uma lista, não a página de um edital). O motivo fica
no log ("Edital lido pelo PDF", "Sem PDF de edital na página", "PDF do edital inacessível", "página
com vários editais tratada como lista"). Link direto para o PDF: como antes.

## Checagem contra o acervo (spec 017)

Antes de gravar, o edital lido (da indicação ou de uma fonte da comunidade) é comparado, sem IA, com
todo o acervo: `data/output/` e `data/arquivo/`, de fontes próprias e da comunidade. A comparação usa
quatro sinais normalizados (`src/components/transforms/edital_identity.py`):

- **órgão**: sigla e nome por extenso contam igual ("CNPq" = "Conselho Nacional de Desenvolvimento
  Científico e Tecnológico"), e as siglas citadas no nome também valem ("CHAMADA CNPQ/CAPES");
- **número/ano**: "Nº 22/2026", "n.º 009/2026", "9-2026" e "Nº 11, DE 3 DE DEZEMBRO DE 2026";
- **prazo** e **título** normalizado.

Regra: os órgãos precisam se cruzar. Com número/ano dos dois lados, número e ano iguais decidem (um
prazo diferente é tratado como prorrogação). Sem número/ano em algum lado, título e prazo precisam ser
iguais (ou os dois sem prazo). O resto é edital diferente.

| Caso | O que acontece | Resposta na indicação |
|------|----------------|------------------------|
| **Já publicado** (outro link) | não grava; log "Já está no portal por <fonte>"; os campos vazios do original são completados, nunca trocados | "✅ Já está no portal por <fonte>: <link do original>", fecha a issue |
| **Alteração** (retificação, errata, prorrogação, aditivo, adendo, suplemento que cita "do Edital nº 3/2026") de edital do acervo | não vira card; o documento entra nos `anexos` do original; prazo, datas, cronograma e valor da alteração passam a valer | "✅ Juntado ao edital <nome> como alteração", fecha a issue |
| **Alteração de edital fora do acervo** | não vira card; fica pendente por até `COMPLEMENTOS_PENDENTES_TTL_DIAS` (365) com os dados já lidos e entra no original, sem nova leitura, quando ele chegar | "⏳ É uma alteração de um edital que ainda não está no portal…", a issue fica aberta; quando juntada, recebe "✅ Juntado…" e é fechada |

"Edital Suplementar FAPESC n.º 66/2025" tem número próprio e não cita outro edital: é edital.

Num edital de **fonte própria**, o que a comunidade juntou fica também em
`registry/complementos_comunidade.json` e é reaplicado sempre que a fonte regrava aquele JSON (todos os
fluxos e o Horizon). Quando a própria fonte passa a trazer o documento ou o campo, o complemento sai
(log "Complemento retirado de …"). Duplicatas e alterações juntadas não são lidas de novo enquanto o
original existir; as pendentes também não.

Falha na checagem (índice de complementos ilegível, acervo que não abre) não bloqueia: o edital é
gravado como antes e o log diz "Checagem contra o acervo pulada". As fontes próprias não são comparadas
entre si.

## Duas entradas no portal (spec 018)

| Formulário | Título | Rótulo | Quem trata |
|------------|--------|--------|------------|
| Indicar edital | `[Indicação] …` | `indicacao-edital` | este fluxo, como descrito acima |
| Indicar fonte de editais | `[Fonte] …` | `indicacao-fonte` | o mesmo fluxo, antes das indicações; vira um pedido de geração de scraper, ver [indicadas_source.md](indicadas_source.md) |

Uma issue de um formulário nunca é tratada pelo outro.

## Respostas e tokens

- **Leitura**: o repositório do portal é público. O workflow usa o `GITHUB_TOKEN` só para ter um
  limite maior.
- **Resposta e fechamento**: exigem `PORTAL_ISSUES_TOKEN`. Sem ele, o fluxo funciona e só registra
  "Respostas puladas". Toda resposta termina com "— coletor do Portal de Editais (resposta
  automática)" e não repete dados do formulário.
- **Criar o token**: GitHub → *Settings → Developer settings → Fine-grained tokens → Generate new
  token*:
  - repositório: só `RafaelDeps/portal_edital`;
  - permissão: *Issues: Read and write*.

  Cadastrar como secret `PORTAL_ISSUES_TOKEN` no fork do coletor (e no `.env`, para rodar
  localmente).

## Scraper da página de editais a partir da indicação (spec 022)

Uma indicação **publicada** pode virar o pedido de um scraper da página de editais da instituição
([indicadas_source.md](indicadas_source.md)): o robô gera o código, abre um PR e um mantenedor o aprova;
só depois a página é lida todo dia. O formulário ganha o campo opcional
**"Página de editais da instituição (opcional)"** (`id: pagina_editais`); vazio, o coletor deduz a
página pelo caminho do link. A resposta "✅ Publicado no portal" ganha a linha:

```text
⏳ Indicação recebida; o portal vai gerar a leitura dessa página e um mantenedor a revisa antes de entrar.
```

Fonte pendente (teto semanal ou IA sem cota) não promete nada na resposta; quando for ativada, a
issue recebe um comentário novo com a mesma frase. Indicação recusada, de domínio com fonte própria
ou sem página confirmada recebe a resposta de sempre.

## Ponto de contato com o portal

- O rótulo do campo novo, `Página de editais da instituição (opcional)`, é lido pelo cabeçalho da
  seção; ele **não pode mudar sem avisar o coletor**. Sem o campo, nada quebra (a dedução cobre).

O formulário marca as issues com o rótulo `indicacao-edital`, mas o rótulo não existe no
repositório. Enquanto não for criado, o coletor acha as indicações pelo título `[Indicação]`.

## Indicação aberta com resultado já guardado (28/11/2026)

Uma indicação que continua **aberta** ainda não foi respondida, mesmo que o coletor já conheça o
resultado. Exemplo: a portal#15 foi recusada em 26/11, quando ainda não existia o
`PORTAL_ISSUES_TOKEN`. Nesse caso o coletor responde com o resultado guardado, sem reler o link e sem
IA:
- **recusa ainda válida**: "❌ Não publicado: <motivo da recusa>";
- **link já processado**: "✅ Já está no portal".


## O que o complemento não traz e o que a leitura recusa (spec 023)

- O complemento completa só campos vazios do edital publicado e **nunca a modalidade**: ela é afirmação
  da origem que leu o edital.
- Um link que é página **sem o PDF do edital** (notícia, resumo) é lido como texto **não oficial**: se não
  tiver prazo, o item não vira fluxo contínuo e é recusado com "sem documento oficial para confirmar o
  prazo"; o link volta a ser lido depois da validade curta (3 dias). Com o PDF do edital, vale como antes.
- Dois itens do mesmo edital na mesma execução viram um card (o de mais campos preenchidos); o outro é
  registrado como repetido e não é lido de novo.
