# Source CAPES

## Objetivo

Coletar os editais abertos da CAPES na página
`https://www.gov.br/capes/pt-br/assuntos/editais-e-resultados-capes` (`src/components/sources/capes_source.py`,
fluxo `src/flows/ingest_capes_flow.py`).

## Como lê

- **Listagem**: a seção "Editais Abertos" da página. Cada link vira uma entrada. `last_listing_count`
  conta as entradas antes da deduplicação.
- **Detalhe**: título, a área de conteúdo da página (`<main>`, sem menu, rodapé e cabeçalho
  "Publicado em … Compartilhe:") como descrição, e os links de documento (`.pdf`, inclusive na forma
  `…/edital.pdf/@@display-file/file`).
- **Documentos lidos (spec 010)**: cada anexo recebe um papel em
  `src/components/sources/document_selection.py`:
  - **edital**: edital, chamada, regulamento;
  - **alteração**: alteração, retificação, rerratificação, aditivo, errata;
  - **apoio**: termo, modelo, portaria, diretriz, formulário, declaração, carta, manual,
    resultado, aviso, anexo… Apoio nunca é escolhido.
- **O que vai para a IA, numa chamada só**: o edital original, as alterações publicadas depois
  dele (no máximo 3, `MAX_ALTERACOES_POR_EDITAL`) e o texto da página, nesta ordem e com
  cabeçalhos.
  - **Ordem dos anexos**: a CAPES lista do mais novo para o mais antigo, então a ordem é invertida.
  - **Por que a página vai junto**: avisos como "ficam encerrados os ciclos" (Aurora) só estão na
    página. Sem edital, vai só a página.
  - **Teto**: o texto tem limite de 120 mil caracteres. Acima dele saem primeiro as alterações
    mais antigas, depois a página.
- **Aviso de encerramento na página** (spec 013): frases fortes como "ficam encerrados os
  ciclos/inscrições/submissões…", "inscrições (estão) encerradas" ou "esgotamento orçamentário / dos
  recursos" encerram o edital sem baixar documentos nem chamar a IA. O item é recusado com
  "encerrado pelo aviso da página" (a recusa vence em 7 dias e a página é relida). "Projetos
  encerrados" (tabela de histórico) e "inscrições prorrogadas" não contam. Motivo: com o calendário
  completo das alterações, a IA ignorava o aviso do Aurora ("esgotamento orçamentário… ficam
  encerrados os ciclos mensais") e publicava o edital como aberto até 2027.
- **Documento escaneado** (spec 013): o original ou a alteração sem texto (ou com texto de menos)
  não é mais descartado. Entra no texto com a marca "(lido como imagem: …)" e vai para a IA na
  mesma chamada: o PDF inteiro no acesso direto, ou o link pelo Jina, que o Gemini busca ele mesmo.
  Ver [ia_extracao.md](ia_extracao.md#leitura-visual-spec-013).
- **Leitura que falha** (download, PDF sem texto acima dos tetos da leitura visual): `read_failure`
  no item. Sem prazo, o normalizador registra erro e tenta de novo em 3 dias, em vez de publicar
  "aberto sem prazo".
- **Filtro por ano**: um item cujo ano inferido seja anterior ao ano corrente é descartado.

A página é HTML estático: **não precisa de navegador**. Até a spec 006 a fonte usava o Playwright
só para pedir o HTML; uma requisição simples traz as mesmas entradas e os mesmos PDFs.

## Bloqueio no GitHub e desvio pelo Jina (issue #7, spec 006)

O `www.gov.br` **derruba toda conexão vinda dos servidores do GitHub Actions** (Azure, EUA), já no
início da conexão. O diagnóstico de 26/11/2026 (execução 45823559474) mostrou:
- `Connection reset by peer` na página inicial, nas páginas da CAPES e do CNPq, na API e no RSS;
- o mesmo resultado com qualquer identificação, IPv4, HTTP/1.1 e tentativas repetidas;
- outros sites do governo (`finep.gov.br`, `dados.gov.br`) respondendo do mesmo servidor;
- do Brasil, tudo funcionando direto.

Por isso todo acesso da fonte ao `www.gov.br` (listagem, página de detalhe e PDF) passa pelo
`GovBrFetcher` (`src/components/sources/govbr_fetcher.py`):

- **Acesso direto primeiro.** Se a conexão cair, o mesmo acesso é refeito pelo **Jina Reader**
  (`https://r.jina.ai/<url>`), um serviço público e gratuito que busca a página a partir dos
  servidores dele. As páginas vêm como o HTML original (`X-Return-Format: html`), e os PDFs como
  texto, que segue direto para a extração por IA.
- **O bloqueio é lembrado:** detectado uma vez, o resto da execução da fonte vai direto pelo Jina.
- **Erro HTTP do próprio `gov.br`** (404, 500) não é bloqueio e segue o tratamento normal.
- **No computador local**, com o acesso direto funcionando, o Jina não é chamado.

Configuração (todas opcionais):

| Variável | Padrão | Para quê |
|---|---|---|
| `JINA_API_KEY` | — | chave gratuita do Jina, se um dia o limite sem cadastro apertar; nunca aparece em log |
| `JINA_MIN_INTERVAL_SEC` | `4` | intervalo entre chamadas ao Jina (o gratuito sem cadastro aceita cerca de 20 por minuto) |
| `JINA_MAX_RETRIES` | `3` | novas tentativas em 429, 5xx ou erro de conexão |
| `JINA_MAX_TOTAL_WAIT_SEC` | `120` | espera máxima acumulada por acesso |
| `JINA_TIMEOUT_SEC` | `60` | timeout de cada chamada ao Jina |

O que aparece em `docs/flow_processing_log.md`:

| Situação | Resultado | Observação |
|---|---|---|
| acesso direto | Sucesso | (normal) |
| desvio pelo Jina | Sucesso | "www.gov.br recusou o acesso direto; N páginas buscadas pelo Jina." |
| direto e desvio falharam | Atenção | "Falha de rede: www.gov.br recusou a conexão e o desvio pelo Jina falhou (jina_429)." |

"Falha de rede" nunca aparece como "A origem não devolveu nenhum item — verificar se o portal
mudou", que continua valendo só quando o site respondeu sem itens.
