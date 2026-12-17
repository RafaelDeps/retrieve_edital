# Fixtures da spec 016 (leitura completa dos editais da comunidade)

Páginas reais baixadas em 16/12/2026 e reduzidas ao essencial: os `<a>` são os originais (texto e
`href`), a estrutura de menu (`nav`, `header`, `footer`) foi mantida e o resto saiu. Contatos pessoais
das páginas foram retirados.

| Arquivo | Origem | Endereço base nos testes |
|---|---|---|
| `fapesc_66_2025.html` | Edital Suplementar FAPESC 66/2025: 7 documentos no conteúdo (edital, manual, formulário `.docx`, 4 resultados) | `https://fapesc.sc.gov.br/edital-suplementar-fapesc-n-o-66-2025-programa-horizonte-europa-2026-2027/` |
| `fapesp_comunicar_ciencia.html` | Edital Comunicar Ciência 2026 (FAPESP): texto do edital na página; PDFs só no menu e no rodapé | `https://fapesp.br/comunicarciencia` |
| `pagina_com_retificacao.html` | sintética: edital e retificação em PDF | `https://www.exemplo.edu.br/editais/edital-3-2026/` |
| `pagina_lista_editais.html` | sintética: 5 PDFs de edital diferentes (guarda de listagem) | `https://www.exemplo.edu.br/editais/` |
| `lista_crescente.html` | sintética: 12 links de 2019 a 2026, do mais antigo para o mais novo | `https://www.exemplo.edu.br/editais/` |

## Casos reais da spec 023 (correções do teste local)

| Caso | Arquivo | Observação |
|---|---|---|
| Notícia da UFMG sobre uma chamada do CNPq, sem prazo (texto não oficial) | `tests/fixtures/fontes_comunidade/noticia.html` | usada em `fluxo_continuo_oficial.feature` |
| CNPq 35/2026 (notícia) | `tests/fixtures/mcti/cnpq_violencia_genero.html` (notícia real do CNPq, salva em 17/12/2026) | a página exata do teste local não estava salva; esta cobre o mesmo caso (notícia do CNPq sem prazo) |
| PIC Jr 09/2026 duas vezes no lote | `tests/fixtures/fontes_comunidade/lista_simples.html` (links reais da UFMG PRPq) | o texto e o prazo vêm da IA simulada |
| Edital oficial sem prazo (continua fluxo contínuo) | PDF montado com `tests/pdf_builder.py` | cenário "The official PDF without a deadline stays continuous flow" |
| Complemento com modalidade | `tests/fixtures/duplicatas/acervo/` (UFES 3/2026) | `modalidade_da_origem.feature` |
