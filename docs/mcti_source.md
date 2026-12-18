# MCTI como fonte própria (spec 021)

O MCTI não tem mais uma página pública de editais:
- a página oficial (`acesso-a-informacao/editais`) pede login;
- "Editais e Comunicados" está parada desde 2024.

As chamadas saem como **notícias** em `gov.br/mcti/pt-br/acompanhe-o-mcti/noticias`. A fonte
`MctiSource` (`src/components/sources/mcti_source.py`, fluxo `ingest_mcti_flow`) lê essas notícias.

## Como lê

1. **Listagem**: lê de 30 em 30 notícias (`?b_start:int=N`), das mais novas para as mais antigas. Para
   na primeira notícia mais antiga que a janela (`MCTI_JANELA_MESES`, padrão 6), ou no teto de páginas
   (`MCTI_MAX_PAGINAS`, padrão 20).
   - A data é a da listagem, que segue a data de atualização da notícia.
   - São cerca de 2 notícias por dia, e a janela cabe em umas 15 páginas.
2. **Filtro sem IA**: só abre a notícia cujo chapéu, título ou linha fina cita "edital", "chamada" ou
   "chamamento". É cerca de 1 por semana. As outras nunca são abertas nem gastam IA.
3. **Links do edital** (no corpo da notícia):
   - **Contam**:
     - documentos (`.pdf`, `.doc(x)`, `.odt`);
     - o `…/@@display-file/file` do gov.br;
     - o arquivo do **Google Drive** (`drive.google.com/file/d/<id>`), baixado por
       `uc?export=download`. É assim que unidades como a AEB e o CDTN publicam;
     - páginas de edital (texto ou endereço com edital, chamada, chamamento, seleção, inscrição ou
       regulamento).
   - **Não contam**:
     - a página inicial de um órgão ("página do CNPq");
     - redes sociais e compartilhamento;
     - outras notícias;
     - links de rastreio do Outlook e o armazenamento pessoal do SharePoint;
     - o visualizador online do Acrobat.
4. **CNPq e Finep**: a notícia é pulada quando **algum** link de edital está no site do CNPq
   (`gov.br/cnpq`, `*.cnpq.br`) ou da Finep (`*.finep.gov.br`), ou quando o título cita a chamada como
   deles ("Chamada CNPq/MCTI…", "MCTI e CNPq abrem…"). As fontes próprias desses órgãos já trazem a
   chamada com o documento oficial.
   - O pulo acontece antes de baixar qualquer documento.
   - O motivo fica 7 dias no índice de recusados, pelo endereço da notícia.
   - Exemplo: a chamada Eureka Brasil-Noruega tem a etapa nacional na Finep e é pulada inteira.
5. **Sem link do edital**: nada é criado, e a notícia volta na execução seguinte. O texto da notícia
   nunca vira o edital, e uma notícia nunca vira fluxo contínuo.
6. **Leitura**: cada documento ainda não processado é lido, até `MCTI_MAX_EDITAIS` (padrão 10) por
   execução.
   - **Documento no gov.br**: lido como na CAPES (`govbr_documents.py`).
   - **Documento fora do gov.br**: baixado direto.
   - **Página de edital**: lida pela spec 016 (`edital_page_reader`), que escolhe o PDF principal.
   - Uma página com mais de 3 editais (ex.: "Editais INMA 2026") é uma lista e não gera card.
   - O texto da notícia vai junto como contexto.
   - Falha de download ou PDF sem texto preenche `read_failure`, e o edital não é publicado como aberto.
7. **Acervo**: o fluxo usa `check_collection=True` (spec 017). Uma chamada que já está no portal por
   outra fonte não vira um segundo arquivo.

O `link` do edital é o endereço do documento ou da página do edital, não o da notícia (identidade da
spec 019). O índice de processados (`registry/processed_editais.json`, chave `mcti`) guarda esse
endereço. A fonte está em `OCR_SOURCES`, então a releitura e a reextração de abertos valem para ela.

## Acesso

Todo acesso ao `www.gov.br` passa pelo `GovBrFetcher`. No GitHub Actions o gov.br recusa a conexão, e o
acesso desvia pelo Jina Reader (ver [cnpq_source.md](cnpq_source.md#bloqueio-no-github-e-desvio-pelo-jina-issue-7-spec-006)).
Daqui do Brasil, o site responde devagar (de 10 a 20 s por página) e recusa acessos em paralelo; a fonte
acessa uma página de cada vez.

## O que esperar

O levantamento de 17/12/2026 (420 notícias, de 25/05 a 16/12/2026) mostrou o seguinte:
- 36 notícias passaram pelo filtro;
- a maioria leva ao CNPq ou à Finep, ou não tem link;
- viram edital do MCTI as chamadas da Embrapii e de unidades do ministério (CDTN/Granioter, AEB, Ibict)
  e algumas internacionais.

São **poucos editais por mês**, e isso é o esperado: a fonte existe para não perder as chamadas que só o
MCTI anuncia.

A linha de log de cada execução mostra o que aconteceu:

```text
[mcti] janela: 380 notícias; edital: 26; CNPq: 14; Finep: 5; sem link: 4; já lidos: 2; lidos agora: 1; acima do teto: 0; falhas: 0
```

## Variáveis

| Variável | Padrão | Uso |
|---|---|---|
| `MCTI_JANELA_MESES` | `6` | idade máxima da notícia |
| `MCTI_MAX_PAGINAS` | `20` | páginas da listagem por execução |
| `MCTI_MAX_EDITAIS` | `10` | documentos novos lidos por execução; o resto fica para o dia seguinte |
