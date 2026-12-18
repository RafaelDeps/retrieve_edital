"""Scraper para a Pró-Reitoria de Pesquisa da UFMG (PRPq)."""

import re
from urllib.parse import urljoin
from bs4 import BeautifulSoup

NOME = "UFMG PRPq Editais"
FONTE_KEY = "ufmg_prpq_editais"
ORGAO = "UFMG PRPq"
AMBITO = "institucional"
PAGINA = "https://www.ufmg.br/prpq/editais/"

_EDITAL_REGEX = re.compile(r"edital|chamada", re.IGNORECASE)


def extrair_links(html_content, url):
    soup = BeautifulSoup(html_content or "", "html.parser")
    achados = []
    vistos = set()

    # Procurar especificamente dentro da seção de editais para evitar menus e notícias laterais
    container = soup.find("div", class_="editals") or soup.find("main") or soup

    for ancora in container.find_all("a", href=True):
        texto = " ".join(ancora.get_text(" ").split())
        endereco = urljoin(url, ancora["href"])

        if not texto or not _EDITAL_REGEX.search(texto):
            continue

        if endereco in vistos:
            continue

        vistos.add(endereco)
        achados.append({"url": endereco, "texto": texto})

    return achados


def proxima_pagina(html_content, url):
    soup = BeautifulSoup(html_content or "", "html.parser")
    ancora = soup.find("a", class_="nextpostslink", href=True)
    if not ancora:
        ancora = soup.find("a", rel="next", href=True)
    return urljoin(url, ancora["href"]) if ancora else None
