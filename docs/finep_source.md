# Source FINEP (Chamadas Públicas)

## Objetivo

O **FinepSource** extrai as chamadas públicas em situação **aberta** da FINEP consumindo a **API oficial do portal** (Liferay Headless / Objects) — a mesma que o widget de busca do site usa no navegador.

## Por que a API e não scraping

Em 2026 o portal foi migrado. A URL antiga passou a redirecionar:

```
http://www.finep.gov.br/chamadas-publicas/chamadaspublicas?situacao=aberta
  → 301 → https://www.finep.gov.br/oportunidades
```

A página nova é uma SPA: o HTML servido **não contém nenhum edital**, e o parser baseado em Playwright passou a extrair zero itens. Como o runner reportava `Sucesso, delta 0`, a queda ficou invisível de **2026-03-15 até 2026-07-27**. Diagnóstico completo em [spec_finep_cnpq_horizon.md](spec_finep_cnpq_horizon.md).

## Endpoints usados

| Endpoint | Uso |
|----------|-----|
| `POST /o/oauth2/token` | Token OAuth2 (`grant_type=client_credentials`, Basic auth) |
| `GET /o/c/chamadapublicas?filter=situacao eq 'aberta'` | Listagem paginada das chamadas abertas |
| `GET /o/c/chamadapublicas/{id}/documentos?pageSize=500` | Anexos da chamada |

### Credenciais

O Liferay embute o par de cliente público no bundle JS servido a qualquer visitante anônimo — é o mecanismo padrão para expor dados públicos a um front-end. O `FinepCredentialResolver` **descobre o par no bundle em tempo de execução**, localizando o uso `btoa(\`${id}:${secret}\`)` e resolvendo os literais (os nomes das variáveis mudam a cada build). Há um par conhecido como fallback.

Isso é deliberado: se a FINEP rotacionar o segredo, o source se adapta em vez de quebrar em silêncio de novo.

## Mapeamento de campos

| Campo da API | Uso no pipeline |
|--------------|-----------------|
| `titulo` | **nome** |
| `descricaoRawText` (fallback: `descricao` sem HTML) | **descrição** |
| `dataDePublicacao` (fallback: `vigenciaInicio`) | cronograma `Data de publicação` → **data_abertura** |
| `prazoProposto` | cronograma `Prazo para envio de propostas` → **data_encerramento** |
| `situacao` | **status** |
| `temaPrincipal`, `taxonomyCategoryBriefs`, `publicoAlvo`, `tipoDeOportunidade`, `regiao` | **tags** |
| `documentoProprietario` (PDF) / `documentoAberto` (ODT) | **anexos** — prefere o PDF |
| `id` | URL pública `finep.gov.br/e/chamada-publica/222684/{id}` |
| `databaseId` | chave do portal antigo, usada só para deduplicação |

> Os rótulos do cronograma (`Data de publicação`, `Prazo para envio de propostas`) são exatamente os que o `EditalNormalizer` reconhece. O rótulo antigo (`Prazo de envio da proposta`) **não casava** com nenhum token do normalizer, e por isso deixava `data_encerramento` vazio.

> `publicoAlvo` e `tipoDeOportunidade` entram como tags por ora. A tarefa **INF-02** os promove a campos próprios do domínio (`publico_alvo`, `modalidade`).

## Filtro por ano de referência

Aceita chamadas cujo prazo caia **no ano de referência ou depois**. A API já garante `situacao = aberta`, então uma chamada aberta com prazo distante continua sendo oportunidade válida — diferente do parser antigo, que só aceitava o ano de referência e o seguinte.

Chamadas **sem `prazoProposto`** são mantidas: são de fluxo contínuo (ex.: `COOPERAÇÃO ICT-EMPRESA – 01/2017`, aberta desde 2017). Elas ficam com `data_encerramento` vazio, o que é o dado correto.

Quando também faltam `vigenciaFim` **e** `tipoDeOportunidade`, o source declara `modalidade = fluxo-contínuo`: a combinação das três ausências é o padrão dessas peças na API. Assim o portal distingue "candidate-se a qualquer momento" de "prazo desconhecido" — antes, `data_encerramento` vazio significava as duas coisas.

| Origem do ano | Prioridade |
|---------------|------------|
| Parâmetro `reference_year=` | 1 |
| Variável de ambiente `REFERENCE_YEAR` | 2 |
| Ano atual do sistema | 3 |

Implementação: `src.config.get_reference_year()`.

## Deduplicação

O source aceita **`processed_urls`** e reconhece **duas** chaves para a mesma chamada:

- a URL pública nova: `https://www.finep.gov.br/e/chamada-publica/222684/{id}`
- a chave do portal antigo: `http://www.finep.gov.br/chamadas-publicas/chamadapublica/{databaseId}`

Os 10 editais coletados antes da migração estão registrados no formato antigo. Sem esse reconhecimento, todos voltariam como novos e duplicariam a saída.

## Mesma chamada com dois ids (spec 019)

A API às vezes devolve a mesma chamada com dois ids: uma página com o edital e outra sem documento
(caso real: "Programa de Investimento em Startups Inovadoras 2ª Rodada", ids 721708 e 721681, edital de
2017 com inscrições até 26/12/2017; as duas páginas ainda dizem "Inscrição: Aberta"). A entrada sem
documento caía na dedução de fluxo contínuo abaixo e aparecia aberta no portal.

Agora, entradas com o mesmo título, a mesma data de publicação e o mesmo começo da descrição (300
caracteres normalizados) são a mesma chamada: fica a que tem documento de edital (empate: a de maior
id), e as outras são ignoradas com o log `FINEP: entrada repetida sem documento ignorada`. Sem irmã, a
regra de fluxo contínuo continua como está. A limpeza da spec 019 junta os pares já gravados (ver
[etl_architecture.md](etl_architecture.md)).

## Chamada sem prazo na API (spec 010)

Sem `prazoProposto` e com um anexo de edital, a fonte baixa o edital (com as rerratificações
publicadas depois dele) e o manda como texto, com `document_role="prazo"`. A escolha do anexo usa a
mesma regra da CAPES (`document_selection.py`), na ordem da API. Sem um "Edital" simples, vale a
rerratificação mais recente (o edital consolidado).

No normalizador, esse documento só complementa:
- **da fonte**: nome, descrição, tags, público e âmbito (o nome da API é o oficial e define o
  arquivo);
- **da IA**: cronograma, encerramento, declaração de fluxo contínuo e categoria (reduzida às 3 da
  FINEP), na mesma chamada. `categorize_finep_by_description` não é chamada.

Sem prazo também no edital, a chamada é publicada como `fluxo-contínuo`. Sem anexo de edital, vale a
dedução antiga (sem prazo, vigência nem tipo de oportunidade → `fluxo-contínuo`), e o item entra na
releitura semanal.

## Categorização e elegibilidade (Transform)

No **EditalNormalizer**, a **categoria** dos editais FINEP é definida pela **IA** (Gemini por padrão; Mistral opcional) a partir da descrição, em uma de: **divulgação de conhecimento**, **extensão**, **inovação**. Requer `GEMINI_API_KEY` (ou `MISTRAL_API_KEY` com `LLM_PROVIDER=mistral`); sem chave, mantém a categoria da fonte.

**Spec 011**: uma **leitura curta** da descrição (`read_eligibility`) devolve, numa chamada só, a categoria **e** a elegibilidade (titulação, grandes áreas, requisitos) e o público. Ela substitui a categorização separada, então o custo continua sendo 1 chamada. Quando o edital é lido para achar o prazo (spec 010), a elegibilidade vem dessa leitura. O público declarado pela API vale sobre o lido; o vocabulário passou a ser `ict` (+ `empresa`), `startup` e `empresa`.

É uma chamada de texto barata, não OCR — o source nunca baixa PDF para a IA. Manter essa etapa preserva o enum de categorias que o portal espera.

## Uso

```bash
python -m src.flows.ingest_finep_flow
```

```python
from src.flows.ingest_finep_flow import run_pipeline

run_pipeline(reference_year=2026)
run_pipeline(reference_year=2026, max_pages=1)  # limita as páginas da API (100 itens/página)
```

## Contrato (ISource)

- **Entrada:** nenhuma (consome a API configurada).
- **Saída:** `List[RawEdital]` com `raw_agency="FINEP"`, `document_type="edital"`, `raw_status` da API e os campos opcionais `raw_cronograma`, `raw_tags`, `raw_anexos` preenchidos quando disponíveis.
- **Falha de rede** devolve lista vazia e zera `last_listing_count`; falha ao buscar documentos **não** invalida o edital.
- **`last_listing_count`** expõe quantas chamadas a origem devolveu antes da deduplicação. É o número que o runner usa para separar "portal sem novidade" de "source quebrado" (ver [src/flow_health.py](../src/flow_health.py)).

## Dependências

Não usa mais **Playwright**. O source depende apenas de `requests`.
