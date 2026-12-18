"""Scrapers de teste (spec 022): o texto de um arquivo de scraper para uma página de listagem qualquer."""

import re
from pathlib import Path
from urllib.parse import urlparse

SCRAPER_TEMPLATE = '''NOME = "{nome}"
FONTE_KEY = "{key}"
ORGAO = "{orgao}"
AMBITO = "institucional"
PAGINA = "{pagina}"

import re
from bs4 import BeautifulSoup
from urllib.parse import urljoin

_EDITAL = re.compile(r"(edital|chamada).*\\d", re.IGNORECASE)


def extrair_links(html, url):
    soup = BeautifulSoup(html, "html.parser")
    achados, vistos = [], set()
    for a in soup.find_all("a", href=True):
        texto = " ".join(a.get_text(" ").split())
        endereco = urljoin(url, a["href"])
        if endereco in vistos or not (_EDITAL.search(texto) or endereco.lower().endswith(".pdf")):
            continue
        vistos.add(endereco)
        achados.append({{"url": endereco, "texto": texto}})
    return achados


def proxima_pagina(html, url):
    soup = BeautifulSoup(html, "html.parser")
    a = soup.find("a", rel="next", href=True)
    return urljoin(url, a["href"]) if a else None
'''


def key_for(pagina: str) -> str:
    parsed = urlparse(pagina)
    return re.sub(r"[^a-z0-9]+", "_", (parsed.netloc + parsed.path).lower()).strip("_")[:40]


def write_scraper(folder: Path, pagina: str, orgao: str, nome: str = "") -> str:
    """Grava o scraper da página na pasta e devolve a `FONTE_KEY`."""
    key = key_for(pagina)
    text = SCRAPER_TEMPLATE.format(nome=nome or orgao, key=key, orgao=orgao, pagina=pagina)
    Path(folder, f"{key}.py").write_text(text, encoding="utf-8")
    return key
