from re import *
NOME = "Hostil"
FONTE_KEY = "import_estrela"
ORGAO = "Hostil"
AMBITO = "nacional"
PAGINA = "https://www.ufmg.br/prpq/editais/"



def extrair_links(html, url):
    return [{"url": "https://www.ufmg.br/prpq/a.pdf", "texto": "Edital"}]
