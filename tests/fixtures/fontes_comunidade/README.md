# Fixtures da spec 015 (fontes da comunidade), hoje usadas pela descoberta da página (spec 022)

Páginas reais baixadas em 10/12/2026 e reduzidas ao essencial: os `<a>` são os
originais (texto e `href`), a estrutura de menu (`nav`, `header`, `footer`) foi
mantida e o resto (scripts, estilos, imagens) saiu.

| Arquivo | Origem | Endereço base nos testes |
|---|---|---|
| `lista_simples.html` | UFMG PRPq, lista de editais (pág. 1, sem a paginação) | `https://www.ufmg.br/prpq/editais/` |
| `lista_paginada.html` | UFMG PRPq, pág. 1 com a paginação | `https://www.ufmg.br/prpq/editais/` |
| `lista_paginada_p2.html` | UFMG PRPq, pág. 2 | `https://www.ufmg.br/prpq/editais/page/2/` |
| `lista_js_vazia.html` | FAPEMIG, chamadas abertas (montada por JS: só o menu chega no HTML) | `https://fapemig.br/pt/chamadas_abertas_oportunidades_fapemig/` |
| `noticia.html` | UFMG PRPq, notícia de uma chamada do CNPq | `https://www.ufmg.br/prpq/noticia/chamada-cnpq-mir-no-23-2026-programa-lelia-gonzalez-de-fomento-a-pesquisa/` |
| `home_instituicao.html` | UFMG PRPq, página inicial (menu com "Editais") | `https://www.ufmg.br/prpq/` |
| `lista_com_dica.html` | PRPPG/UFES, editais PIBITI (`div.editais` + links da barra lateral) | `https://prppg.ufes.br/editais` |

Acréscimo à mão: o link "Anexo I – Formulário de inscrição" em `lista_simples.html`
(para cobrir o descarte de anexo), e a classe `editais` no bloco de conteúdo de
`lista_com_dica.html` (no original, `field-item even`).
