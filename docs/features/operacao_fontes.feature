Feature: Operação das fontes da comunidade
  As someone who knows where an institution publishes its editais
  I want to suggest that page through the portal form and see sources that stop working
  So that the portal follows new sources and nobody misses one that went down

  # ---- Cadastro pelo formulário (US1) --------------------------------------------------

  Scenario: A form with a real list of editais becomes an active source
    Given the portal has a source form for "https://www.ufmg.br/prpq/editais/" from "UFMG – Pró-Reitoria de Pesquisa"
    When the indications flow runs on 2026-12-16
    Then the source "https://www.ufmg.br/prpq/editais/" is active from the source form
    And the form is answered with "📡 A partir de agora o portal acompanha os editais de UFMG – Pró-Reitoria de Pesquisa em https://www.ufmg.br/prpq/editais/"
    And the form is closed
    And the AI confirmed 1 page

  Scenario: A page that is not a list of editais is refused
    Given the portal has a source form for "https://www.ufmg.br/prpq/" from "UFMG"
    When the indications flow runs on 2026-12-16
    Then no source is registered
    And the form is answered with "❌ Fonte não cadastrada: a página não parece uma lista de editais"
    And the form is closed

  Scenario: A page of one of our own sources is refused without AI
    Given the portal has a source form for "https://www.gov.br/cnpq/pt-br/chamadas" from "CNPq"
    When the indications flow runs on 2026-12-16
    Then no source is registered
    And the form is answered with "o portal já lê os editais dessa instituição pelas fontes próprias"
    And the AI confirmed 0 pages

  Scenario: A page already followed is refused
    Given the source "https://www.ufmg.br/prpq/editais/" is already registered
    And the portal has a source form for "https://ufmg.br/prpq/editais" from "UFMG"
    When the indications flow runs on 2026-12-16
    Then the form is answered with "essa página já é acompanhada"
    And the form is closed
    And the AI confirmed 0 pages

  Scenario: Over the weekly cap the source waits and the form stays open
    Given 5 sources were activated this week
    And the portal has a source form for "https://www.ufmg.br/prpq/editais/" from "UFMG"
    When the indications flow runs on 2026-12-16
    Then the source "https://www.ufmg.br/prpq/editais/" is pending
    And the form is answered with "⏳ Fonte aceita"
    And the form is open
    When the indications flow runs on 2026-12-24
    Then the source "https://www.ufmg.br/prpq/editais/" is active from the source form
    And the form is answered with "📡 A partir de agora o portal acompanha os editais de UFMG"
    And the form is closed

  Scenario: With the AI unavailable nothing changes and the form waits
    Given the AI is unavailable
    And the portal has a source form for "https://www.ufmg.br/prpq/editais/" from "UFMG"
    When the indications flow runs on 2026-12-16
    Then no source is registered
    And the form was not answered
    And the form is open

  Scenario: An invalid page link is refused without AI
    Given the portal has a source form for "www.ufmg.br/prpq editais" from "UFMG"
    When the indications flow runs on 2026-12-16
    Then the form is answered with "o link da página não é válido"
    And the form is closed
    And the AI confirmed 0 pages

  Scenario: The example edital leads to the list when the page given is not one
    Given the portal has a source form for "https://www.ufmg.br/prpq/noticia/chamada-cnpq-mir-no-23-2026-programa-lelia-gonzalez-de-fomento-a-pesquisa/" from "UFMG" with the example "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf"
    When the indications flow runs on 2026-12-16
    Then the source "https://www.ufmg.br/prpq/editais/?o=aberto" is active from the source form
    And the AI confirmed at most 2 pages

  Scenario: A disabled page suggested again comes back
    Given the source "https://www.ufmg.br/prpq/editais/" was disabled on 2026-12-01
    And the portal has a source form for "https://www.ufmg.br/prpq/editais/" from "UFMG"
    When the indications flow runs on 2026-12-16
    Then the source "https://www.ufmg.br/prpq/editais/" is active from the source form
    And the form is closed

  Scenario: Forms beyond the cap wait for the next run
    Given the portal has 7 source forms with invalid links
    When the indications flow runs on 2026-12-16
    Then 5 forms were answered

  Scenario: A page that does not open gets three tries
    Given the portal has a source form for "https://www.fora-do-ar.edu.br/editais/" from "Universidade Fora"
    When the indications flow runs on 2026-12-16
    And the indications flow runs on 2026-12-17
    And the indications flow runs on 2026-12-20
    Then the form was not answered
    When the indications flow runs on 2026-12-23
    Then the form is answered with "a página não abriu em 3 tentativas"
    And the form is closed

  Scenario: Edital and source forms in the same run follow their own paths
    Given the portal has an edital indication with an invalid link
    And the portal has a source form for "https://www.ufmg.br/prpq/editais/" from "UFMG"
    When the indications flow runs on 2026-12-16
    Then the edital indication is answered with "link inválido"
    And the source "https://www.ufmg.br/prpq/editais/" is active from the source form

  # ---- Aviso de fonte caída (US2) --------------------------------------------------------

  Scenario: The 14th failing day disables the source and opens one alert
    Given the active source "https://www.ufmg.br/prpq/editais/" failed for 13 days until 2026-12-15
    And its page is down
    When the daily reading runs on 2026-12-16
    Then the source "https://www.ufmg.br/prpq/editais/" is disabled
    And 1 alert was opened for "www.ufmg.br"
    And the flow stats say "avisos_desativacao=1"
    When the daily reading runs on 2026-12-17
    Then 1 alert was opened for "www.ufmg.br"

  Scenario: A source that comes back before 14 days raises no alert
    Given the active source "https://www.ufmg.br/prpq/editais/" failed for 7 days until 2026-12-15
    When the daily reading runs on 2026-12-16
    Then the source "https://www.ufmg.br/prpq/editais/" is active
    And no alert was opened

  Scenario: A failed alert does not stop the disabling and is retried
    Given the active source "https://www.ufmg.br/prpq/editais/" failed for 13 days until 2026-12-15
    And its page is down
    And the collector issues are not writable
    When the daily reading runs on 2026-12-16
    Then the source "https://www.ufmg.br/prpq/editais/" is disabled
    And no alert was opened
    When the collector issues are writable again
    And the daily reading runs on 2026-12-17
    Then 1 alert was opened for "www.ufmg.br"

  Scenario: A source suggested again after the alert can alert again
    Given the active source "https://www.ufmg.br/prpq/editais/" failed for 13 days until 2026-12-15
    And its page is down
    When the daily reading runs on 2026-12-16
    And the portal has a source form for "https://www.ufmg.br/prpq/editais/" from "UFMG"
    And its page is back
    And the indications flow runs on 2027-01-10
    Then the source "https://www.ufmg.br/prpq/editais/" is active from the source form
    And the source "https://www.ufmg.br/prpq/editais/" has no alert date

  # ---- Resumo das fontes (US3) --------------------------------------------------------------

  Scenario: The run summary shows every source
    Given the active source "https://www.ufmg.br/prpq/editais/" failed for 0 days until 2026-12-15
    And the active source "https://fapemig.br/chamadas/" failed for 5 days until 2026-12-15
    And the disabled source "https://www.inst.edu.br/editais/"
    And the run summary goes to a file
    When the daily reading runs on 2026-12-16
    Then the run summary has 3 sources
    And the run summary shows "https://fapemig.br/chamadas/" with 6 failing days

  Scenario: An empty registry says so
    Given the run summary goes to a file
    When the daily reading runs on 2026-12-16
    Then the run summary says "Nenhuma fonte da comunidade cadastrada."

  Scenario: Outside GitHub Actions the summary goes to the log
    When the daily reading runs on 2026-12-16
    Then the log says "Resumo das fontes da comunidade"
