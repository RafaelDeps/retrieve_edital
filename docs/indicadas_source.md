# Source: fontes indicadas (spec 022)

Uma indicação da comunidade ([comunidade_source.md](comunidade_source.md)) traz um edital só, ou a
página onde a instituição lista os editais (formulário "Indicar fonte de editais"). Desde a spec 022
essa página vira **um scraper escrito por IA, revisado por uma pessoa e aprovado em pull request**. Não
existe mais o leitor genérico da spec 015: cada site tem o seu código, com testes sobre a página real.

| Peça | Arquivo |
|---|---|
| Registro de pedidos e fontes (estados, travas, saúde) | `src/indicadas_store.py`, `registry/fontes_indicadas.json` |
| Entrada dos pedidos (indicação publicada e formulário `[Fonte]`) | `src/indicadas/enqueue.py` |
| Geração (prompt, tentativas, molde de testes) | `src/indicadas/generator.py`, `src/indicadas/generation_run.py` |
| Verificação estática e isolamento do código gerado | `src/indicadas/static_check.py`, `sandbox.py`, `sandbox_worker.py` |
| Relatório da leitura real, PR e respostas | `src/indicadas/report.py`, `pull_requests.py`, `publish.py`, `replies.py` |
| Descoberta e sincronização dos scrapers aprovados | `src/indicadas/discovery.py`, `sync.py` |
| Leitura diária | `src/components/sources/indicada_source.py`, `src/flows/ingest_indicadas_flow.py` (passo `INDICADAS`) |
| Os scrapers aprovados | `src/components/sources/indicadas/<fonte_key>.py` |

## Do pedido ao PR

1. **Entrada** (passo `COMUNIDADE` do job diário): a indicação publicada, ou a issue `[Fonte]`, resolve a
   página de editais (campo do formulário, ou dedução confirmada pelo pré-filtro e pela IA, como na
   spec 015) e vira um **pedido `pendente`** no registro. Domínio já coberto por fonte própria, host
   genérico e página já pedida são barrados **antes de qualquer chamada à IA**.
2. **Geração** (job `gerar-fontes`, passo "Gerar"): até `INDICADAS_MAX_POR_EXECUCAO` pedidos por
   execução, na ordem de chegada, respeitando o teto de PRs abertos e o limite semanal. Cada pedido tem até
   3 tentativas no dia: a IA escreve o arquivo, a verificação estática o examina, a função roda no
   isolamento sobre a página real, os arquivos de apoio saem de molde e o teste gerado roda de verdade.
   Cada falha volta como texto para o prompt da tentativa seguinte.
3. **PR** (passo "Abrir os PRs"): ramo `fonte-indicada/<fonte_key>` com **só** o scraper, a página real
   salva, os links esperados, o teste, o cenário BDD e o relatório. O PR abre só com testes verdes e pelo
   menos 1 link. O merge é sempre do mantenedor. O PR vai para o ramo `INDICADAS_PR_BASE` (vazio = o ramo onde o CI roda); por ora, um ramo de teste do fork, e só depois de tudo aprovado o código segue para a org.
4. **Respostas** (passo "Responder"): ⏳ recebida, 🛠️ em revisão (com o link do PR), 📡 aprovada, ❌ barrada,
   não suportada (com o motivo) ou recusada na revisão; rótulos `fonte-pendente`, `fonte-pr-aberto`,
   `fonte-aprovada`, `fonte-nao-suportada`.

Enquanto o PR não é aprovado, o edital indicado **não aparece** em lugar nenhum do acervo.

## O arquivo do scraper

Uma função pura que recebe o HTML e devolve os links dos editais; o coletor faz o resto (rede, leitura do
edital, tetos, tema, prazo, acervo). Contrato completo em
`specs/022-indicacao-gera-codigo/contracts/scraper_indicado.md`.

```python
NOME = "..."; FONTE_KEY = "..."; ORGAO = "..."; AMBITO = "institucional"; PAGINA = "https://..."
def extrair_links(html, url): ...        # [{"url": absoluta, "texto": "..."}]
def proxima_pagina(html, url): ...       # opcional: URL da próxima página ou None
```

Só pode importar `re`, `html`, `json`, `unicodedata`, `datetime`, `typing`, `dataclasses`,
`urllib.parse`, `collections`, `itertools`, `string` e `bs4`.

## Segurança do código gerado

O código gerado roda **antes** de qualquer revisão, a partir do conteúdo de uma página qualquer, então:

- a página entra no prompt **como dado entre delimitadores**, reduzida (sem scripts, estilos e
  comentários);
- a **verificação estática** (`ast`, sem executar) barra imports fora da lista, `os`/`sys`/`subprocess`/
  `socket`/`requests`, `eval`/`exec`/`open`/`getattr`, atributos `__x__`, `import *` e código no nível do
  módulo;
- o scraper **não tem rede nem arquivo**: só transforma texto em lista de links. A busca das páginas é do
  código confiável, só no domínio indicado;
- a função roda num **subprocesso isolado** (`python -I`, `env={}`, pasta temporária, limites de memória e
  de CPU, tempo máximo, saída limitada), com `builtins` reduzidos, `__import__` com lista e gancho de
  auditoria que barra rede, processo e arquivo. **O mesmo isolamento vale na execução diária**, depois do
  merge: o arquivo nunca é importado no processo do job;
- os testes do PR são **gerados por molde**, não pela IA;
- no CI, a chave da IA só existe no passo "Gerar", o token de PR só no passo "Abrir os PRs" e o token das
  issues só no passo "Responder"; o checkout não guarda credencial (`persist-credentials: false`).

**Limite honesto:** o gancho de auditoria do CPython não é uma fronteira absoluta contra código hostil
determinado. Por isso o projeto não tenta filtrar o que o scraper faz com a rede: ele simplesmente não
recebe rede, arquivo nem ambiente, e a revisão humana do PR continua sendo a última barreira.

## Quando a geração falha

3 tentativas no mesmo dia; depois a issue recebe o motivo (por exemplo, "a página só carrega por
JavaScript") e o pedido vira `nao_suportado`. Nada é tentado de novo sozinho; indicar a página de novo cria
um pedido novo.

## Travas e variáveis (`.env.example`)

| Trava | Valor padrão |
|---|---|
| tentativas por pedido por dia | 3 (`INDICADAS_TENTATIVAS_DIA`) |
| PRs de geração abertos ao mesmo tempo | 5 (`INDICADAS_MAX_PRS_ABERTOS`) |
| PRs novos em 7 dias | 3 (`INDICADAS_MAX_PRS_SEMANA`) |
| pedidos atendidos por execução | 2 (`INDICADAS_MAX_POR_EXECUCAO`) |
| editais lidos no relatório | 3 (`INDICADAS_RELATORIO_MAX`) |

Pedidos além de um teto ficam `pendentes` com o motivo (⏳ na issue) e são atendidos depois, em ordem de
chegada; nenhum se perde. Sem permissão para listar os PRs, **nada é gerado** (o teto não poderia ser
garantido).

## Leitura diária (passo `INDICADAS`)

Roda logo depois de `COMUNIDADE`. Descobre os scrapers (`ast`, sem importar), sincroniza o registro
(arquivo novo = PR aprovado; `hash` novo numa fonte desativada = correção aprovada; PR fechado sem merge) e
lê cada scraper ativo pelo roteiro comum: filtro de tema, prazo, identidade e checagem contra o acervo
(spec 017). Quem leu há mais tempo vai primeiro (rodízio sob o teto por execução).

## Saúde e correção

- Um scraper que lê pelo menos 1 link no dia zera o contador; página que não abriu (`rede: …`) não conta.
- **14 dias seguidos** sem ler editais (`sem links` ou `erro do scraper`) desativam a fonte, abrem uma issue
  de aviso no fork do coletor (`fonte-desativada`) e enfileiram um **pedido de correção**: o robô gera uma
  versão nova (recebendo o código antigo e a página nova) e abre um PR `fonte-indicada/<fonte_key>-v<n>`.
- A fonte antiga fica desativada até o mantenedor aprovar a correção; no máximo uma correção aberta por
  fonte.

## Resumo da execução

O passo `INDICADAS` escreve no `GITHUB_STEP_SUMMARY` a tabela das fontes (instituição, página, estado,
última leitura, dias sem leitura, editais) e a dos pedidos em andamento (estado, motivo e PR).

## O que configurar no repositório (fim da spec)

| O quê | Onde |
|---|---|
| Secret `GERACAO_PR_TOKEN` (opcional; escopo de PR e conteúdo **neste** repositório) | secrets do repositório do CI. Sem ele, o PR abre com o token do workflow, que **não dispara** os testes do PR |
| "Allow GitHub Actions to create and approve pull requests" | Settings → Actions → General |
| `GEMINI_API_KEY`, `PORTAL_ISSUES_TOKEN` | já existem |

## O que mudou em relação à spec 015

Saíram o leitor genérico (`FontesComunidadeSource`), o cadastro `registry/fontes_comunidade.json`, o
fluxo `FONTES_COMUNIDADE` e as variáveis `FONTES_COMUNIDADE_*` (agora `INDICADAS_*`). Ficaram a descoberta
da página de editais (`listing_discovery`, com pré-filtro e confirmação pela IA), a leitura das issues
`[Fonte]` e as respostas na issue. O JSON dos editais agora leva a `fonte_key` do próprio scraper e
continua com o campo aditivo `fonte_comunidade` (ver [output_contract.md](output_contract.md)).
