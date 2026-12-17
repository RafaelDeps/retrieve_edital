Feature: The modality comes only from the source that read the edital
  As someone who consults the portal
  I want "fluxo contínuo" to be shown only when the edital itself says so
  So that another source never turns an edital with a deadline into an open-forever one

  # Real editais of tests/fixtures/duplicatas/acervo; today is 2026-12-16.

  Background:
    Given the portal collection has the real editais of the fixture

  Scenario: A community item that says fluxo contínuo does not give the modality to a published edital
    Given the community brings the edital "UFES 3/2026" with the modality "fluxo-contínuo" and the audience "pesquisadores"
    When the collection check runs
    Then the published edital "UFES 3/2026" has no modality
    And the published edital "UFES 3/2026" has the audience "pesquisadores"

  Scenario: The other empty fields are still completed
    Given the community brings the edital "UFES 3/2026" with the modality "fluxo-contínuo" and the audience "pesquisadores"
    When the collection check runs
    Then the log says "campos completados pela comunidade: publico_alvo"

  Scenario: A stored complement with a modality keeps working for the other fields
    Given a stored complement of "UFES 3/2026" with the modality "fluxo-contínuo" and the audience "pesquisadores"
    When the source rewrites the edital and the complements are reapplied
    Then the published edital "UFES 3/2026" has no modality
    And the published edital "UFES 3/2026" has the audience "pesquisadores"

  Scenario: The modality the source declared stays
    Given the published edital "UFES 3/2026" declared the modality "fluxo-contínuo"
    And the community brings the edital "UFES 3/2026" with the modality "outra" and the audience "pesquisadores"
    When the collection check runs
    Then the published edital "UFES 3/2026" has the modality "fluxo-contínuo"
