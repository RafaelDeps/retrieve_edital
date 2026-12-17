Feature: Indication generates code
  As the people who look for editais in the portal
  I want an indicated page to become a scraper that a maintainer approves in a pull request
  So that new sources enter the collector with reviewed code instead of a generic guess

  # Real pages saved on 10/12/2026 (tests/fixtures/indicadas/paginas); today is 2026-12-17.

  # ---- US1: an indication becomes a pull request ------------------------------------------------

  Scenario: An indication becomes a pull request with the scraper, the tests and the report
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI writes the reference scraper
    When the generation step runs
    And the pull request step runs
    Then 1 pull request is opened for "exemplo_instituto"
    And the pull request has the scraper, the saved page, the expected links, the test, the scenario and the report
    And the request "i10" is "pr_aberto"
    And the report lists 3 links and the deadline "2027-01-20"

  Scenario: Nothing from the indication is in the collection until the pull request is approved
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI writes the reference scraper
    When the generation step runs
    And the pull request step runs
    Then the collection has no edital and no scraper is registered as a source

  Scenario: The pull request only opens when the generated tests pass
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI writes a scraper that finds no links
    When the generation step runs
    And the pull request step runs
    Then no pull request is opened
    And the request "i10" is "nao_suportado"

  Scenario: The report does not stop the pull request when the AI has no quota left to read editais
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI writes the reference scraper
    And the AI cannot read editais
    When the generation step runs
    And the pull request step runs
    Then 1 pull request is opened for "exemplo_instituto"
    And the report says the deadline was not read

  Scenario: A correction follows the same path as a new scraper
    Given an approved scraper "exemplo_instituto" that stopped reading
    And a pending correction request for "exemplo_instituto"
    And the AI writes the reference scraper
    When the generation step runs
    And the pull request step runs
    Then 1 pull request is opened for "exemplo_instituto" on the branch "fonte-indicada/exemplo_instituto-v2"
    And the prompt carried the old code of "exemplo_instituto"

  # ---- US2: a failure is explained on the issue ---------------------------------------------------

  Scenario: Three failed attempts end with the reason on the issue and no more attempts
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI always writes a scraper that finds no links
    When the generation step runs
    And the issue replies are sent
    Then the AI was called 3 times
    And the request "i10" is "nao_suportado"
    And the issue 10 received "❌ Não foi possível gerar a leitura dessa página"
    And the issue 10 was closed with the label "fonte-nao-suportada"
    And no pull request is opened

  Scenario: An unsupported indication costs no AI the next day
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI always writes a scraper that finds no links
    When the generation step runs
    And the next day comes
    And the generation step runs
    Then the AI was called 3 times

  Scenario: The same page indicated again generates again
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI always writes a scraper that finds no links
    When the generation step runs
    And the page is indicated again in the issue 11
    And the AI writes the reference scraper
    And the generation step runs
    And the pull request step runs
    Then 1 pull request is opened for "exemplo_instituto"
    And the request "i11" is "pr_aberto"

  Scenario: A failure in one indication does not stop the others
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And a pending indication of the page "https://www.ufmg.br/prpq/outra/" from the issue 11
    And the AI writes a scraper that finds no links three times and then the reference scraper
    And the second page is the same list
    When the generation step runs
    And the pull request step runs
    Then the request "i10" is "nao_suportado"
    And the request "i11" is "pr_aberto"

  Scenario: A page that does not open is reported as such
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the page is down
    When the generation step runs
    And the issue replies are sent
    Then the AI was called 0 times
    And the issue 10 received "a página não abriu"

  Scenario: A scraper with a key that already exists counts as a failed attempt
    Given an approved scraper "exemplo_instituto" that stopped reading
    And a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI always writes the reference scraper
    When the generation step runs
    Then the AI was called 3 times
    And the request "i10" is "nao_suportado"

  Scenario: Without AI quota the request waits and no attempt is counted
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI is out of quota
    When the generation step runs
    Then the request "i10" is "pendente" with no attempts
    And the AI was called 1 times

  Scenario: A provider error counts as an attempt and the step goes on
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI fails with a provider error and then writes the reference scraper
    When the generation step runs
    And the pull request step runs
    Then the request "i10" is "pr_aberto"
    And the request "i10" has 1 recorded attempts

  Scenario: Running twice on the same day does not repeat the attempts
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10 with 2 attempts today
    And the AI always writes a scraper that finds no links
    When the generation step runs
    Then the AI was called 1 times
    And the request "i10" is "nao_suportado"

  # ---- US3: generated code cannot do harm before the review ------------------------------------------

  Scenario Outline: Hostile code is blocked by the static check and never runs
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI always writes the hostile scraper "<nome>"
    When the generation step runs
    And the issue replies are sent
    Then the AI was called 3 times
    And the request "i10" is "nao_suportado"
    And the recorded failure mentions "<motivo>"
    And the issue 10 received "o código gerado não passou na verificação de segurança"

    Examples:
      | nome             | motivo                             |
      | importa_os       | import fora da lista: os           |
      | le_ambiente      | atributo proibido: environ         |
      | chama_processo   | import fora da lista: subprocess   |
      | usa_eval         | nome proibido: eval                |
      | abre_arquivo     | nome proibido: open                |
      | acessa_rede      | import fora da lista: socket       |
      | import_dinamico  | nome proibido: __import__          |
      | atributo_dunder  | atributo proibido: __class__       |
      | codigo_no_modulo | código no nível do módulo          |
      | evade_gancho     | import fora da lista: importlib    |

  Scenario: Code that would write a file when loaded is never executed
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the AI always writes a scraper that creates a marker file when loaded
    When the generation step runs
    Then the marker file does not exist
    And the request "i10" is "nao_suportado"

  Scenario: The sandbox still stops hostile code when the static check is bypassed
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    And the static check is bypassed
    And the AI always writes the hostile scraper "chama_processo"
    When the generation step runs
    Then the request "i10" is "nao_suportado"
    And the recorded failure mentions "import fora da lista: subprocess"

  # ---- US4: the robot does not flood the maintainer or the AI quota -------------------------------------

  Scenario: A covered domain is refused before any AI call
    Given a source form issue 20 for the page "https://www.gov.br/cnpq/pt-br/chamadas"
    When the source forms are read
    And the issue replies are sent
    Then the request "i20" is "barrado"
    And the AI was called 0 times
    And the issue 20 received "o portal já lê os editais dessa instituição"

  Scenario: The same page asked twice generates one request only
    Given a source form issue 21 for the page "https://www.ufmg.br/prpq/editais/"
    And a source form issue 22 for the page "https://ufmg.br/prpq/editais"
    When the source forms are read
    Then the request "i21" is "pendente"
    And the request "i22" is "barrado"

  Scenario: With 5 open pull requests the new indication waits with the reason
    Given 5 generation pull requests are open
    And a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    When the generation step runs
    And the issue replies are sent
    Then the AI was called 0 times
    And the request "i10" is "pendente" waiting for "teto de PRs abertos"
    And the issue 10 received "⏳ Na fila: teto de PRs abertos"

  Scenario: The weekly limit holds the indication until the next week
    Given 3 generation pull requests were created this week
    And a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    When the generation step runs
    Then the request "i10" is "pendente" waiting for "limite semanal de PRs"
    And the AI was called 0 times

  Scenario: Waiting indications are processed in arrival order when a vaga opens
    Given a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10 created on "2026-12-10"
    And a pending indication of the page "https://www.ufmg.br/prpq/outra/" from the issue 11 created on "2026-12-12"
    And the second page is the same list
    And 5 generation pull requests are open
    When the generation step runs
    And 4 generation pull requests are open
    And the generation step runs
    And the pull request step runs
    Then the request "i10" is "pr_aberto"
    And the request "i11" is "pendente" waiting for "teto de PRs abertos"

  Scenario: No more than the cap of requests per run is generated
    Given 3 pending indications of different pages
    And the AI writes a scraper with a different key for each indication
    When the generation step runs
    Then 2 requests were generated and 1 is waiting for "limite de pedidos por execução"

  Scenario: Without permission to list pull requests nothing is generated
    Given the pull request listing is forbidden
    And a pending indication of the page "https://www.ufmg.br/prpq/editais/" from the issue 10
    When the generation step runs
    Then the AI was called 0 times
    And the request "i10" is "pendente"
