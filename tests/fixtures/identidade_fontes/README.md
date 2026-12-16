# Fixtures da spec 019 (identidade e estado nas fontes próprias)

`acervo/output` e `acervo/arquivo`: cópias de `data/output` e `data/arquivo` em 16/12/2026, com os nomes
de arquivo reais, sem alteração:

| Caso | Arquivos | Esperado |
|------|----------|----------|
| FAPES 10, 28 e 29/2026 | dois arquivos de cada (link com `?v=` diferente; um com sufixo `_xxxxxx`) | um arquivo por edital |
| EIC Pathfinder (Advanced Materials, Biotechnology, DeepRAP) | dois arquivos de cada em `arquivo` (código com e sem `-2026-`) | fica o do código com ano |
| NEB REGEN-03 | o tópico e o `-CANCELLED`, os dois abertos | o cancelado vira encerrado |
| FINEP Startups 2ª rodada | 721708 (aberto, sem anexo) e 721681 (encerrado, com o edital) | fica o da 721681 |
| ERA Fellowships, Clean Industrial Deal Decarbonisation | 2026 em `arquivo`, 2027 em `output` (mesmo nome de arquivo) | intocados |
| Space Critical EEE Components | calls 03-83 e 07-83 e dois tópicos com subtítulo | intocados |

`finep_itens.json`: os dois itens da API da FINEP (`/o/c/chamadapublicas`) e os documentos de cada um,
montados a partir dos JSONs acima e das páginas públicas vistas em 16/12/2026
(`finep.gov.br/e/chamada-publica/222684/721708` sem documento, `…/721681` com o PDF do edital).
