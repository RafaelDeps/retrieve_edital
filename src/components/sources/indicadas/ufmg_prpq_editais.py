import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup

NOME = "UFMG Pró-Reitoria de Pesquisa"
FONTE_KEY = "ufmg_prpq_editais"
ORGAO = "UFMG PRPq"
AMBITO = "institucional"
PAGINA = "https://www.ufmg.br/prpq/editais/"

_EDITAL = re.compile(r"edital|chamada", re.IGNORECASE)


def extrair_links(html_content, url):
    soup = BeautifulSoup(html_content or "", "html.parser")
    achados = []
    vistos = set()
    
    # Procurar na seção específica de editais para evitar menus e notícias laterais
    container = soup.find("div", class_="editals") or soup
    
    for ancora in container.find_all("a", href=True):
        texto = " ".join(ancora.get_text(" ").split())
        endereco = urljoin(url, ancora["href"])
        
        if not _EDITAL.search(texto):
            continue
            
        # Evitar links de navegação ou filtros da página
        if "?o=" in endereco or "/page/" in endereco:
            continue
            
        if endereco in vistos:
            continue
            
        vistos.add(endereco)
        achados.append({"url": endereco, "texto": texto})
        
    return achados


def proxima_pagina(html_content, url):
    soup = BeautifulSoup(html_content or "", "html.parser")
    ancora = soup.find("a", class_="nextpostslink", href=True)
    if ancora:
        return urljoin(url, ancora["href"])
    return None
