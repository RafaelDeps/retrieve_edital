Feature: Leitura completa dos editais da comunidade
  As someone who consults the portal
  I want community editais read from the official document, newest first
  So that they show deadline, schedule and attachments like the other sources

  # ---- Leitura pelo documento principal (US1) ---------------------------------

  Scenario: An edital page is read from the edital PDF and keeps its attachments
    Given a community source that lists the edital page "fapesc_66_2025.html"
    And the edital PDF of that page is available
    When the community sources flow runs on 2026-12-16
    Then the AI read the edital PDF together with the page
    And the published edital has 7 attachments, the first one being "ACESSE O EDITAL COMPLETO"
    And no result, manual or form was downloaded

  Scenario: An amendment is read together with the edital
    Given a community source that lists the edital page "pagina_com_retificacao.html"
    And the edital PDF and its amendment are available
    When the community sources flow runs on 2026-12-16
    Then the AI read the edital and the amendment in a single call

  Scenario: Site PDFs never become the edital
    Given a community source that lists the edital page "fapesp_comunicar_ciencia.html"
    When the community sources flow runs on 2026-12-16
    Then the AI read only the page text
    And the published edital has 0 attachments

  Scenario: A page without documents is read as before
    Given a community source that lists an edital page without documents
    When the community sources flow runs on 2026-12-16
    Then the AI read only the page text

  Scenario: A missing edital PDF falls back to the page
    Given a community source that lists the edital page "fapesc_66_2025.html"
    And the edital PDF of that page is down
    When the community sources flow runs on 2026-12-16
    Then the AI read only the page text
    And the published edital has 7 attachments, the first one being "ACESSE O EDITAL COMPLETO"
    And the log says "PDF do edital inacessível"

  Scenario: A scanned edital PDF goes to the visual reading
    Given a community source that lists the edital page "fapesc_66_2025.html"
    And the edital PDF of that page is scanned
    When the community sources flow runs on 2026-12-16
    Then the AI received 1 document to read as an image

  Scenario: A page with many editais is treated as a list
    Given a community source that lists the edital page "pagina_lista_editais.html"
    When the community sources flow runs on 2026-12-16
    Then the AI read only the page text
    And no result, manual or form was downloaded

  # ---- Mais novos primeiro (US2) ------------------------------------------------

  Scenario: The cap per source goes to the newest editais
    Given a community source whose listing is "lista_crescente.html" with every edital available
    And the cap per source is 5
    When the community sources flow runs on 2026-12-16
    Then the editais read were "Edital PIBIC 2026/2027, Edital 09/2026, Edital 04/2026, Edital 02/2026, Edital do Programa de Bolsas de Extensão"
    And 7 links of the listing are in neither index

  Scenario: The next day reads the next newest
    Given a community source whose listing is "lista_crescente.html" with every edital available
    And the cap per source is 5
    When the community sources flow runs on 2026-12-16
    And the community sources flow runs on 2026-12-17
    Then the editais read on the last run were "Edital 08/2025, Edital 04/2024, Edital 03/2023, Edital 07/2022, Edital 01/2021"

  Scenario: Old editais are never refused for their year
    Given a community source whose listing is "lista_crescente.html" with every edital available
    And the cap per source is 12
    When the community sources flow runs on 2026-12-16
    Then 12 editais were read
    And no link of the listing was refused

  Scenario: The rotation between sources still holds
    Given a community source whose listing is "lista_crescente.html" with every edital available
    And a second community source with 4 new editais
    And the cap per run is 5
    When the community sources flow runs on 2026-12-16
    And the community sources flow runs on 2026-12-17
    Then the first listing fetched on the last run was the second source

  # ---- Indicação avulsa (US3) ------------------------------------------------------

  Scenario: A suggestion with an edital page is read from the edital PDF
    Given the portal has a suggestion pointing to the edital page "fapesc_66_2025.html"
    And the edital PDF of that page is available
    When the community flow runs on 2026-12-16
    Then the AI read the edital PDF together with the page
    And the published edital has 7 attachments, the first one being "ACESSE O EDITAL COMPLETO"
    And the suggestion is answered with "✅ Publicado no portal"

  Scenario: A suggestion with a direct PDF link is read as before
    Given the portal has a suggestion pointing directly to the edital PDF
    When the community flow runs on 2026-12-16
    Then the AI read the PDF file
    And the published edital has 0 attachments
