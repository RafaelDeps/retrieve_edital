Feature: Approved indicated scrapers
  As someone who consults the portal
  I want the pages of approved scrapers read every day with the same rules as the other sources
  So that an indicated institution is followed like any own source, and fixed when its page changes

  Background:
    Given the portal collection has the real editais of the fixture
    And an approved scraper for the page "https://www.exemplo.edu.br/editais/"

  # ---- US6: the same rules as always ---------------------------------------------------------------

  Scenario: A concurso is refused and the research call is published
    Given the page lists "Edital 01/2026 de apoio a projetos de pesquisa"
    And the AI reads it as "EDITAL Nº 01/2026 - APOIO A PROJETOS DE PESQUISA" from "INSTITUTO EXEMPLO" until 2027-03-10
    And the page lists "Concurso público para professor efetivo"
    When the indicated sources flow runs on 2026-12-17
    Then 1 new edital was published
    And the published edital has the source key "instituto_exemplo" and the community origin "https://www.exemplo.edu.br/editais/"

  Scenario: An expired deadline is discarded
    Given the page lists "Edital 02/2026 de apoio a projetos de pesquisa"
    And the AI reads it as "EDITAL Nº 02/2026 - APOIO A PROJETOS" from "INSTITUTO EXEMPLO" until 2026-01-10
    When the indicated sources flow runs on 2026-12-17
    Then no new edital was published

  Scenario: An edital already in the collection by another source is not published again
    Given the page lists "Edital 3/2026 de apoio a grupos de pesquisa"
    And the AI reads it as "EDITAL Nº 03/2026 - APOIO A GRUPOS DE PESQUISA" from "UFES" until 2027-03-10
    When the indicated sources flow runs on 2026-12-17
    Then no new edital was published
    And the log says "Já está no portal por indicação da comunidade"

  Scenario: A scraper with a syntax error is ignored and the others keep running
    Given the page lists "Edital 01/2026 de apoio a projetos de pesquisa"
    And the AI reads it as "EDITAL Nº 01/2026 - APOIO A PROJETOS DE PESQUISA" from "INSTITUTO EXEMPLO" until 2027-03-10
    And a broken scraper file in the scrapers folder
    When the indicated sources flow runs on 2026-12-17
    Then 1 new edital was published
    And the log says "Scraper ignorado (quebrado.py)"

  Scenario: A flow without scrapers ends well and reads nothing
    Given there is no approved scraper
    When the indicated sources flow runs on 2026-12-17
    Then no new edital was published
    And the log says "Scrapers indicados ativos: 0"

  Scenario: A new file in the scrapers folder approves the open request
    Given the request "i10" has an open pull request 55 for the scraper "instituto_exemplo"
    When the indicated sources flow runs on 2026-12-17
    And the issue replies are sent
    Then the request "i10" is "aprovado"
    And the source "instituto_exemplo" is active
    And the issue 10 received "📡 A partir de agora o portal acompanha os editais"

  Scenario: A pull request closed without merge is recorded
    Given the request "i11" has an open pull request 56 for the scraper "outro_site"
    And the pull request 56 was closed without merge
    When the indicated sources flow runs on 2026-12-17
    And the issue replies are sent
    Then the request "i11" is "fechado_sem_merge"
    And the issue 11 received "foi recusada na revisão"

  # ---- US5: a scraper that breaks is fixed by a new pull request -------------------------------------------

  Scenario: 14 days without reading disable the source and queue a correction
    Given the page has no edital links
    When the indicated sources flow runs every day from 2026-12-01 to 2026-12-14
    Then the source "instituto_exemplo" is disabled
    And the correction request "cinstituto_exemplo-1" is "pendente"
    And an alert issue about "www.exemplo.edu.br" was opened

  Scenario: Thirteen days are not enough
    Given the page has no edital links
    When the indicated sources flow runs every day from 2026-12-01 to 2026-12-13
    Then the source "instituto_exemplo" is active with 13 days without reading
    And there is no correction request

  Scenario: A day with links resets the count
    Given the page has no edital links
    And the indicated sources flow runs every day from 2026-12-01 to 2026-12-10
    And the page lists "Edital 01/2026 de apoio a projetos de pesquisa"
    And the AI reads it as "EDITAL Nº 01/2026 - APOIO A PROJETOS DE PESQUISA" from "INSTITUTO EXEMPLO" until 2027-03-10
    When the indicated sources flow runs on 2026-12-11
    Then the source "instituto_exemplo" is active with 0 days without reading

  Scenario: A network failure does not count as a day without reading
    Given the page is down
    When the indicated sources flow runs every day from 2026-12-01 to 2026-12-20
    Then the source "instituto_exemplo" is active with 0 days without reading
    And there is no correction request

  Scenario: A disabled source is not read and gets one correction only
    Given the page has no edital links
    And the indicated sources flow runs every day from 2026-12-01 to 2026-12-14
    When the indicated sources flow runs every day from 2026-12-15 to 2026-12-20
    Then the page was not fetched on 2026-12-20
    And there is exactly 1 correction request

  Scenario: An approved correction brings the source back with the count reset
    Given the page has no edital links
    And the indicated sources flow runs every day from 2026-12-01 to 2026-12-14
    And the correction request "cinstituto_exemplo-1" has an open pull request 70
    When the scraper file is replaced by a corrected version
    And the indicated sources flow runs on 2026-12-15
    Then the source "instituto_exemplo" is active with 1 days without reading
    And the correction request "cinstituto_exemplo-1" is "aprovado"
