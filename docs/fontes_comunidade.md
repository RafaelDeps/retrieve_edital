# Source: fontes da comunidade (spec 015)

Uma indicação da comunidade (spec 009, [comunidade_source.md](comunidade_source.md)) traz um
edital só. Quando ela é publicada, o coletor tenta transformar a **página onde a instituição lista os
editais** numa fonte lida todo dia. Não há código gerado: cada fonte é uma entrada no cadastro
`registry/fontes_comunidade.json`, e uma fonte genérica (`FontesComunidadeSource`) lê todas.

| Peça | Arquivo |
|---|---|
| Cadastro (travas, estados, saúde) | `src/community_sources_store.py` |
| Links de edital numa página (funções puras) | `src/components/sources/listing_links.py` |
| Descoberta e confirmação da página | `src/components/sources/listing_discovery.py` |
| Leitura diária | `src/components/sources/fontes_comunidade_source.py` |
| Promoção (cria a fonte) | `src/flows/ingest_comunidade_flow.py` (`promote_published`, `activate_pending`) |
| Fluxo diário | `src/flows/ingest_fontes_comunidade_flow.py` (runner: `FONTES_COMUNIDADE`, logo depois de `COMUNIDADE`) |

## Como a fonte nasce

Só indicações **publicadas** a partir da entrada desta spec viram fonte (indicações antigas não são
revisitadas).

1. **Página de editais**: o campo opcional "Página de editais da instituição" do formulário, quando
   é uma URL válida. Vazio, o coletor **deduz**: os diretórios acima do link do edital (do mais
   próximo para a raiz, sem pastas de arquivos como `wp-content/uploads`) e a raiz do site; das
   páginas buscadas, os links do menu com "editais", "chamadas" ou "seleções" entram na frente da
   fila (um nível só).
2. **Pré-filtro sem IA**: a página precisa ter pelo menos 2 links de edital. Na dedução, precisa
   também apontar para o edital indicado.
3. **Confirmação pela IA** (`confirm_listing_page`): só o endereço, o título e até 40 textos de link
   vão no pedido. Resposta `{"e_lista_de_editais": bool, "motivo": str}`.
4. **Travas** (abaixo). Passou: a fonte entra `ativa`, e a resposta na issue ganha a linha
   `📡 A partir de agora o portal acompanha os editais de <instituição> em <página>.`

A instituição é a do formulário ("Órgão de fomento / Instituição"); na falta, o órgão lido do edital
publicado (que pode ser só o financiador: o PIC Jr da UFMG é "FAPEMIG").

### Pelo formulário "Indicar fonte de editais" (spec 018)

O portal também tem um formulário só para a página de editais (issues `[Fonte] …`, rótulo
`indicacao-fonte`, campos "Página de editais da instituição", "Instituição", "Exemplo de edital dessa
página", "Tipo de oferta" e "Observações"). O fluxo de indicações trata essas issues logo depois de
ativar as pendentes, antes das indicações de edital (`src/flows/source_suggestions.py`):

1. link inválido, página coberta por fonte própria, host genérico, página já acompanhada (com ou sem
   `www`, `http` ou `https`, `/` no fim) e teto por domínio: recusa **sem IA**;
2. confirmação da página como acima (pré-filtro + IA); não confirmada e com exemplo de edital, o
   coletor tenta as páginas deduzidas do exemplo. As duas tentativas juntas usam no máximo
   `FONTES_COMUNIDADE_MAX_CONFIRMACOES` (2) chamadas de IA;
3. confirmada: fonte `ativa` (ou `pendente` pelo teto semanal), com `origem: "formulario_fonte"` e o
   `tipo_oferta` marcado (só registro, não muda a leitura). Página **desativada** indicada de novo volta
   a `ativa`.

| Resultado | Resposta | Issue |
|-----------|----------|-------|
| fonte ativa | `📡 A partir de agora o portal acompanha os editais de <instituição> em <página>.` | fecha |
| pendente (teto semanal) | `⏳ Fonte aceita; entra na leitura em até 7 dias…`; na ativação, a frase 📡 | aberta; fecha na ativação |
| recusada | `❌ Fonte não cadastrada: <motivo>` | fecha |
| IA indisponível | nenhuma; volta na próxima execução | aberta |
| página não abre | nenhuma nas 2 primeiras tentativas (3 dias entre elas); recusa na 3ª | aberta; fecha na 3ª |

No máximo `FONTES_COMUNIDADE_MAX_FORMULARIOS` (5) issues por execução, das mais antigas para as mais
novas. "Observações" nunca é repetida nas respostas nem guardada. Sem `PORTAL_ISSUES_TOKEN`, o cadastro
acontece e a resposta sai numa execução com token.

## Travas

| Trava | Efeito |
|---|---|
| Domínio com fonte própria (FAPES, FINEP, CNPq, CAPES, CONIF, IFES PRPPG/PROEX/SIGPesq/AGIFES, Horizon) | sem fonte; o `www.gov.br` só é bloqueado nos caminhos `/cnpq` e `/capes` |
| Host genérico (Google Drive/Docs, Forms, GitHub, redes sociais, encurtador) | sem fonte |
| Página já cadastrada (qualquer estado; `/editais` = `/editais/`) | sem fonte |
| Mais de `FONTES_COMUNIDADE_MAX_POR_DOMINIO` páginas do domínio (desativadas não contam) | sem fonte |
| `FONTES_COMUNIDADE_MAX_NOVAS_SEMANA` ativadas nos últimos 7 dias | entra `pendente` ("teto semanal") |
| IA sem cota na confirmação | entra `pendente` ("IA indisponível") |

As pendentes são verificadas no começo de cada execução do fluxo `COMUNIDADE`: dentro do teto, viram
`ativa` (as de "IA indisponível" refazem a confirmação) e a issue de origem recebe um comentário com a
linha 📡. Página que a IA recusar nessa nova tentativa é desativada.

## Leitura diária

Para cada fonte ativa, da lida há mais tempo para a mais recente:

1. busca a página (acesso direto; conexão recusada passa pelo desvio do Jina, um controle por host);
2. separa os links de edital (`candidate_links`):
   - fora: menu (`nav`, `header`, `footer`), âncoras, imagens, planilhas, compactados, página de outro
     host, documento de apoio (resultado, anexo, termo, modelo…), errata/retificação que não diz qual
     edital altera e página que é outra lista (caminho `/category/` ou `/tag/`, ou texto no plural sem número, como "Chamadas em
     andamento");
   - dentro: links com vocabulário de edital ou documento (`.pdf`, `.doc`, `.docx`, `.odt`), inclusive
     documento em outro host, e a alteração que cita o edital ("Retificação nº 1 do Edital 3/2026",
     spec 017), que é juntada ao original;
   - página e PDF com o mesmo texto: fica o PDF;
3. sem nenhum link e com `FONTES_COMUNIDADE_NAVEGADOR` ligado: segunda tentativa com o Playwright;
4. segue a paginação (`rel="next"`, "Próxima", "»") até `FONTES_COMUNIDADE_MAX_PAGINAS` páginas;
5. descarta o que já é conhecido (acervo, índices de processados, recusas válidas);
6. ordena os links novos dos mais novos para os mais antigos, sem IA (spec 016): ano do texto do link
   (senão do nome do arquivo, senão do caminho), depois o número do edital no ano (`09/2026` antes de
   `04/2026`), depois a ordem da página. Links sem ano vêm depois dos do ano atual e antes dos de anos
   passados. Nenhum link é descartado pelo ano (um edital antigo pode seguir em fluxo contínuo);
7. lê no máximo `FONTES_COMUNIDADE_MAX_LINKS_POR_FONTE` por fonte e
   `FONTES_COMUNIDADE_MAX_LINKS_POR_EXECUCAO` no total. O excedente não entra em índice nenhum e volta
   no dia seguinte; a fonte que ficou sem vez pelo teto por execução não marca `ultima_leitura_em` e é
   lida primeiro na próxima.

Cada link novo segue o caminho da indicação avulsa: filtro de tema sem IA, extração com verificação de
tema, regras de publicação. Link que é a **página** de um edital é lido pelo documento principal
(spec 016, ver [comunidade_source.md](comunidade_source.md#leitura-pelo-documento-principal-spec-016)). Índices na chave `fontes_comunidade`; recusa "prazo encerrado" vale
`FONTES_COMUNIDADE_TTL_ENCERRADO_DIAS` (365), para os editais antigos da primeira leitura não
voltarem à IA toda semana.

Antes de gravar, o edital passa pela checagem contra o acervo (spec 017, ver
[comunidade_source.md](comunidade_source.md#checagem-contra-o-acervo-spec-017)): edital já publicado
por outro link não é gravado de novo, e alteração entra no edital original.

Saída: `fonte_key: "comunidade"`, tag `indicação da comunidade` e o campo `fonte_comunidade`
(`{"dominio", "instituicao", "pagina_editais"}`), ver [output_contract.md](output_contract.md).

## Estados e saúde

| Estado | Quando |
|---|---|
| `ativa` | lida todo dia |
| `pendente` | teto semanal ou IA indisponível na confirmação (`motivo_pendencia`) |
| `desativada` | `FONTES_COMUNIDADE_DIAS_FALHA` dias seguidos com falha, domínio que ganhou fonte própria, ou página recusada ao refazer a confirmação (`motivo_desativacao`) |

- **Falha** = erro de rede (`ultimo_erro: "rede: <motivo>"`) ou página sem link de edital
  (`"sem links"`). Conta **por dia**: duas execuções no mesmo dia somam uma falha. Sucesso zera.
- **Reativar**: indicar a mesma página pelo formulário `[Fonte]` do portal (spec 018), ou editar
  `estado` para `"ativa"` no JSON. A primeira leitura zera o contador e limpa os campos de desativação.
- **Aviso de desativação** (spec 018): quando uma fonte é desativada, a leitura diária abre uma issue
  neste repositório ("Fonte da comunidade desativada: <domínio>", rótulo `fonte-desativada`) com a
  página, a instituição, o motivo, o último erro, os dias de falha e como reativar. Uma por desativação
  (`aviso_desativacao_em`); sem permissão ou com erro, fica no log e é tentada de novo no dia seguinte.
  O workflow precisa de `issues: write`.
- **Resumo** (spec 018): cada leitura diária escreve no resumo da execução do GitHub Actions (e no log)
  uma tabela com instituição, página, estado, último sucesso, dias de falha e editais publicados de cada
  fonte.
- Nenhuma transição apaga a entrada: o histórico fica no arquivo.

## Dica de leitura (`dica`)

Para páginas com muitos links parecidos fora da lista, edite a entrada:

```json
"dica": {"seletor_css": "div.editais", "padrao_link": "/files/field/anexo/"}
```

- `seletor_css`: só os links dentro desse bloco contam (o menu deixa de ser excluído);
- `padrao_link`: expressão regular que a URL precisa casar.

Dica inválida é ignorada com aviso no log.

## Variáveis

| Variável | Padrão | Uso |
|---|---|---|
| `FONTES_COMUNIDADE_MAX_NOVAS_SEMANA` | 5 | fontes ativadas por janela de 7 dias |
| `FONTES_COMUNIDADE_MAX_POR_DOMINIO` | 3 | páginas cadastradas por domínio |
| `FONTES_COMUNIDADE_MAX_CANDIDATAS` | 5 | páginas buscadas na descoberta, por indicação |
| `FONTES_COMUNIDADE_MAX_CONFIRMACOES` | 2 | confirmações pela IA, por indicação |
| `FONTES_COMUNIDADE_MAX_LINKS_POR_FONTE` | 5 | links novos lidos por fonte e execução |
| `FONTES_COMUNIDADE_MAX_LINKS_POR_EXECUCAO` | 20 | links novos lidos por execução |
| `FONTES_COMUNIDADE_MAX_PAGINAS` | 2 | páginas seguintes da listagem |
| `FONTES_COMUNIDADE_DIAS_FALHA` | 14 | dias seguidos com falha até desativar |
| `FONTES_COMUNIDADE_TTL_ENCERRADO_DIAS` | 365 | validade da recusa "prazo encerrado" |
| `FONTES_COMUNIDADE_NAVEGADOR` | `1` | `0` desliga a segunda tentativa com Playwright |
| `FONTES_COMUNIDADE_MAX_FORMULARIOS` | 5 | issues `[Fonte]` tratadas por execução (spec 018) |
| `COMPLEMENTOS_PENDENTES_TTL_DIAS` | 365 | dias que uma alteração espera o edital original (spec 017) |

Valor inválido ou ≤ 0 usa o padrão e registra aviso. Cota da IA no pior caso: ~20 leituras por dia
mais até 2 confirmações por indicação publicada.

## Sinais no runner

Linha do fluxo (campos novos sempre no fim):

```text
[flow-stats] raw=12 new=3 fontes_falha=www.ufmg.br:rede,fapemig.br:vazia fontes_desativadas=prppg.ufes.br adiados_teto=7
```

- `raw` = links candidatos achados em todas as páginas; cadastro vazio dá `raw=0` e é normal
  ("Nenhuma fonte da comunidade ativa.").
- **Atenção** com `fontes_falha`, `fontes_desativadas` ou `adiados_teto > 0`. Observações em
  `docs/flow_processing_log.md`:
  - `Fontes com falha: www.ufmg.br (rede), fapemig.br (sem links).`
  - `Fontes desativadas: prppg.ufes.br.`
  - `7 links novos ficaram para a próxima execução (teto).`
- Cadastro ilegível: o fluxo sai com código 1 (Falha) e o arquivo não é regravado.
- Checagem contra o acervo (spec 017), no fim da linha e só quando maiores que zero:
  `duplicatas=N` (editais já publicados por outro link), `alteracoes_juntadas=N` e
  `alteracoes_pendentes=N`. Os mesmos campos aparecem na linha das indicações.
- `avisos_desativacao=N` (spec 018): issues de aviso de fonte desativada abertas na execução.

## Exemplo de entrada

```json
{
 "https://www.ufmg.br/prpq/editais/": {
  "pagina": "https://www.ufmg.br/prpq/editais/",
  "dominio": "www.ufmg.br",
  "instituicao": "UNIVERSIDADE FEDERAL DE MINAS GERAIS",
  "issue": 21,
  "edital_origem": "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf",
  "descoberta": "formulario",
  "estado": "ativa",
  "criada_em": "2026-12-10",
  "ativada_em": "2026-12-10",
  "dica": {"seletor_css": "", "padrao_link": ""},
  "ultima_leitura_em": "2026-12-10",
  "ultimo_sucesso_em": "2026-12-10",
  "dias_falha_seguidos": 0,
  "ultima_falha_em": "",
  "ultimo_erro": "",
  "motivo_pendencia": "",
  "desativada_em": "",
  "motivo_desativacao": ""
 }
}
```

Para cadastrar uma fonte à mão, basta uma entrada assim com `estado: "ativa"`.
