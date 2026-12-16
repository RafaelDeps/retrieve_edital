Feature: Identidade e estado dos editais das fontes próprias
  As someone who consults the portal
  I want each edital of our own sources shown once and with the right state
  So that I never see a repeated card or a cancelled or old call as open

  # ---- FAPES (US1) ---------------------------------------------------------------------

  Scenario: The same FAPES PDF with another cache parameter is not read again
    Given the FAPES edital "edital_fapes_n_28-2026_-_elas_inovam_-lancamento.pdf?v=1794337738000" was already collected
    When the FAPES page lists "edital_fapes_n_28-2026_-_elas_inovam_-lancamento.pdf?v=1794337738426"
    Then no FAPES document is read

  Scenario: A new FAPES PDF is read as before
    Given the FAPES edital "edital_fapes_n_28-2026_-_elas_inovam_-lancamento.pdf?v=1794337738000" was already collected
    When the FAPES page lists "edital_fapes_n_30-2026_-_novo_-lancamento.pdf?v=1794337739000"
    Then 1 FAPES document is read

  Scenario: Other parameters still identify the document
    Given the FAPES edital "documento.pdf?id=10&v=1" was already collected
    When the FAPES page lists "documento.pdf?id=11&v=1"
    Then 1 FAPES document is read

  # ---- Horizon (US2) -------------------------------------------------------------------

  Scenario: A cancelled Horizon topic is not read
    Given the Horizon dataset has the topics "HORIZON-NEB-2027-01-REGEN-03, HORIZON-NEB-2027-01-REGEN-03-CANCELLED"
    When the Horizon source reads the dataset
    Then the Horizon source returns "HORIZON-NEB-2027-01-REGEN-03"

  Scenario: Renamed topics, cancelled topics and legitimate editions in the collection
    Given a copy of the real collection
    When the Horizon cleanup runs
    Then 3 Horizon pairs became one file, keeping the code with the year
    And the file "revitalising_neighbourhoods_around_existing_railway_and_motorway_corridors_701cc2" is closed
    And the ERA Fellowships 2026 and 2027 files are still there
    And the Space Critical EEE Components files are still there

  # ---- FINEP (US3) ---------------------------------------------------------------------

  Scenario: Of two entries of the same FINEP call only the one with the edital is read
    Given the FINEP API returns the calls 721708 and 721681
    When the FINEP source reads the API
    Then the FINEP source returns only the call 721681
    And no FINEP call is declared continuous flow

  Scenario: A FINEP call without a sibling keeps the continuous flow rule
    Given the FINEP API returns only the call 721708
    When the FINEP source reads the API
    Then the FINEP source returns only the call 721708
    And the FINEP call 721708 is declared continuous flow

  # ---- Limpeza (US4) -------------------------------------------------------------------

  Scenario: The cases already published are fixed once
    Given a copy of the real collection
    When the cleanup runs for "fapes, horizon, finep"
    Then 8 corrections were logged
    And the collection has 7 files less
    And each FAPES edital 10, 28 and 29/2026 has one file with the plain name
    And the FINEP call 721681 kept the plain name and is closed
    When the cleanup runs for "fapes, horizon, finep"
    Then 0 corrections were logged
