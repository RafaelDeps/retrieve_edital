"""Scraper de referência (spec 022): lista de editais da PRPq/UFMG. Só lê o HTML."""

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

NOME = "Exemplo Instituto"
FONTE_KEY = "exemplo_instituto"
ORGAO = "UFMG PRPq"
AMBITO = "institucional"
PAGINA = "https://www.ufmg.br/prpq/editais/"

_EDITAL = re.compile(r"edital|chamada", re.IGNORECASE)


def extrair_links(html, url):
    soup = BeautifulSoup(html or "", "html.parser")
    achados = []
    vistos = set()
    for ancora in soup.find_all("a", href=True):
        texto = " ".join(ancora.get_text(" ").split())
        endereco = urljoin(url, ancora["href"])
        if not _EDITAL.search(texto) or not endereco.lower().endswith(".pdf"):
            continue
        if endereco in vistos:
            continue
        vistos.add(endereco)
        achados.append({"url": endereco, "texto": texto})
    return achados


def proxima_pagina(html, url):
    soup = BeautifulSoup(html or "", "html.parser")
    ancora = soup.find("a", rel="next", href=True)
    return urljoin(url, ancora["href"]) if ancora else None
