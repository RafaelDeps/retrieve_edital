"""
Contador da origem na FAPES (alarme falso de 29/11/2026).

Com todos os editais já coletados, a página ainda mostra os grupos; o contador
tem de dizer o que a origem mostrou, não o que é novo, senão o runner acusa
"origem sem itens" num dia normal sem novidade.
"""

from unittest.mock import MagicMock, patch

from src.components.sources.fapes_source import FapesSource

PDF = "https://fapes.es.gov.br/media/Editais/edital-28-2026.pdf"


def _anchor(text, href):
    anchor = MagicMock()
    anchor.text_content.return_value = text
    anchor.get_attribute.return_value = href
    return anchor


def _page_with_one_group():
    title = MagicMock()
    title.count.return_value = 1
    title.text_content.return_value = "EDITAL FAPES Nº 28/2026 - ELAS INOVAM"
    block = MagicMock()

    def block_locator(selector):
        found = MagicMock()
        if selector == "a":
            found.all.return_value = [_anchor("Edital nº 28/2026", PDF)]
        else:
            found.first = title
        return found

    block.locator.side_effect = block_locator
    no_next = MagicMock()
    no_next.count.return_value = 0

    def page_locator(selector):
        found = MagicMock()
        if selector.startswith("div.accordion-item"):
            found.all.return_value = [block]
        else:
            found.first = no_next
            found.all.return_value = []
        return found

    page = MagicMock()
    page.locator.side_effect = page_locator
    return page


def _read(processed):
    page = _page_with_one_group()
    with patch("src.components.sources.fapes_source.sync_playwright") as playwright:
        browser = playwright.return_value.__enter__.return_value.chromium.launch.return_value
        browser.new_page.return_value = page
        source = FapesSource(processed_urls=processed, classifier=MagicMock())
        source.start_urls = ["https://fapes.es.gov.br/inovacao"]
        items = source.read()
    return source, items


def test_known_group_still_counts_as_listed():
    source, items = _read({PDF})
    assert items == []
    assert source.last_listing_count == 1


def test_new_group_counts_once():
    source, items = _read(set())
    assert len(items) == 1 and source.last_listing_count == 1
