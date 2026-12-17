Feature: Continuous flow only with the official document
  As someone who consults the portal
  I want "fluxo contínuo" to be shown only when the official edital says there is no deadline
  So that a news item that does not mention a deadline never turns a call with a deadline into an open-forever one

  # Real editais of the fixture collection; the UFMG news about a CNPq call is a real page.
  # Today is 2026-12-17.

  Background:
    Given the portal collection has the real editais of the fixture
    And an approved scraper for the page "https://www.exemplo.edu.br/editais/"

  Scenario: A news item without a deadline is refused, not published as continuous flow
    Given the page lists "Chamada CNPq 35/2026 notícia de abertura"
    And the AI reads it as "CHAMADA CNPq Nº 35/2026" from "CNPq" without a deadline
    When the indicated sources flow runs on 2026-12-17
    Then no new edital was published
    And the log says "sem documento oficial para confirmar o prazo"
    And the link of the item is refused with "sem documento oficial para confirmar o prazo"

  Scenario: The real UFMG news about a CNPq call is refused the same way
    Given the page lists the real UFMG news "Chamada CNPq MIR nº 23/2026 programa Lélia Gonzalez"
    And the AI reads it as "CHAMADA CNPq MIR Nº 23/2026" from "CNPq" without a deadline
    When the indicated sources flow runs on 2026-12-17
    Then no new edital was published
    And the log says "sem documento oficial para confirmar o prazo"

  Scenario: The official PDF without a deadline stays continuous flow
    Given the page lists the official PDF "Edital 35/2026 oficial"
    And the AI reads it as "CHAMADA CNPq Nº 35/2026" from "CNPq" without a deadline
    When the indicated sources flow runs on 2026-12-17
    Then 1 new edital was published
    And the new edital has the modality "fluxo-contínuo"

  Scenario: A news item with a deadline is published normally
    Given the page lists "Chamada CNPq 35/2026 notícia de abertura"
    And the AI reads it as "CHAMADA CNPq Nº 35/2026" from "CNPq" until 2027-03-10
    When the indicated sources flow runs on 2026-12-17
    Then 1 new edital was published
    And the new edital has no modality

  Scenario: The refusal is tried again after the short validity and published with the official document
    Given the page lists "Chamada CNPq 35/2026 notícia de abertura"
    And the AI reads it as "CHAMADA CNPq Nº 35/2026" from "CNPq" without a deadline
    When the indicated sources flow runs on 2026-12-17
    And the link of the item now serves the official PDF
    And the indicated sources flow runs on 2026-12-18
    Then no new edital was published
    When the indicated sources flow runs on 2026-12-21
    Then 1 new edital was published
    And the new edital has the modality "fluxo-contínuo"

  Scenario: An old card published only from a news item is removed on the re-read
    Given the page lists "Chamada CNPq 35/2026 notícia de abertura"
    And the AI reads it as "CHAMADA CNPq Nº 35/2026" from "CNPq" without a deadline
    And a card was published from that item as continuous flow and a re-read was requested
    When the indicated sources flow runs on 2026-12-17
    Then the card of that item is no longer in the collection

  Scenario: A link that does not open is never published as continuous flow
    Given the page lists "Chamada CNPq 35/2026 notícia de abertura"
    And the link of the item does not open
    When the indicated sources flow runs on 2026-12-17
    Then no new edital was published
