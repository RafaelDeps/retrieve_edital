Feature: Indicated scraper ufmg_prpq_editais
  As the people who look for editais in the portal
  I want the page of "UFMG Pró-Reitoria de Pesquisa" read by an approved scraper
  So that its editais show up without anyone writing a collector by hand

  # Generated from a template (spec 022); the page was saved on 2026-12-18.

  Scenario: The saved page yields the expected links
    Given the saved page of the indicated source "ufmg_prpq_editais"
    When the scraper reads the page in the sandbox
    Then the links are the expected ones
