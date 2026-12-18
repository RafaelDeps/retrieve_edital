Feature: The same edital twice in one run is one card
  As someone who consults the portal
  I want each edital shown once even when a source brings it by two paths in the same run
  So that I never see two cards, two deadlines for the same call

  # Real editais of the fixture collection; the page lists the PIC Jr 09/2026 of the UFMG twice
  # (the edital page and its PDF). Today is 2026-12-17.

  Background:
    Given the portal collection has the real editais of the fixture
    And an approved scraper for the page "https://www.exemplo.edu.br/editais/"

  Scenario: The page and the PDF of the same edital become one card
    Given the page lists "Edital PRPq 09/2026 PIC-JR página do edital"
    And the AI reads it as "EDITAL PRPq Nº 09/2026 - PIC-JR" from "UFMG" until 2027-02-10
    And the page lists "Edital PRPq 09/2026 PIC-JR PDF"
    And the AI reads it as "EDITAL PRPq Nº 09/2026 - PIC-JR" from "UFMG" until 2027-02-10
    When the indicated sources flow runs on 2026-12-17
    Then 1 new edital was published
    And the log says "Já está no portal por"

  Scenario: Different numbers of the same body stay separate
    Given the page lists "Edital PRPq 09/2026 PIC-JR"
    And the AI reads it as "EDITAL PRPq Nº 09/2026 - PIC-JR" from "UFMG" until 2027-02-10
    And the page lists "Edital PRPq 10/2026 PROBIC"
    And the AI reads it as "EDITAL PRPq Nº 10/2026 - PROBIC" from "UFMG" until 2027-02-10
    When the indicated sources flow runs on 2026-12-17
    Then 2 new editais were published

  Scenario: The same number of different bodies stays separate
    Given the page lists "Edital 09/2026 de bolsas da UFMG"
    And the AI reads it as "EDITAL PRPq Nº 09/2026 - BOLSAS DE INICIAÇÃO" from "UFMG" until 2027-02-10
    And the page lists "Edital 09/2026 de pesquisa do CNPq"
    And the AI reads it as "CHAMADA CNPq Nº 09/2026 - PESQUISA APLICADA" from "CNPq" until 2027-03-10
    When the indicated sources flow runs on 2026-12-17
    Then 2 new editais were published

  Scenario: The repeated link is not read again on the next run
    Given the page lists "Edital PRPq 09/2026 PIC-JR página do edital"
    And the AI reads it as "EDITAL PRPq Nº 09/2026 - PIC-JR" from "UFMG" until 2027-02-10
    And the page lists "Edital PRPq 09/2026 PIC-JR PDF"
    And the AI reads it as "EDITAL PRPq Nº 09/2026 - PIC-JR" from "UFMG" until 2027-02-10
    When the indicated sources flow runs on 2026-12-17
    And the indicated sources flow runs on 2026-12-18
    Then 1 new edital was published
    And the AI read 2 documents in total
