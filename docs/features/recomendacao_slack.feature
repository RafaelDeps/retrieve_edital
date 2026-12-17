Feature: Weekly recommendation in Slack
  As the research coordinator
  I want a draft e-mail per open edital in the Slack channel, saying which people of the campus fit it and why
  So that I can forward good opportunities to the right people in time

  Background:
    Given the people of the Horizon fixture
    And the editais of the fixture

  # ---- US2: only people of the campus with Lattes, by their own work ------------------------

  Scenario: Only people from the configured campus with Lattes are recommended
    When the weekly recommendation runs on 2026-11-30
    Then the message recommends "Ana Souza" for "VIOLÊNCIA DE GÊNERO"
    And the messages do not mention "Fábio Outro"
    And the messages do not mention "Gabriel Sem Campus"
    And the messages do not mention "Jefferson O. Andrade"
    And the summary lists "Jefferson O. Andrade" among the people ignored without Lattes

  Scenario: A theme that only belongs to a research group does not recommend anyone
    When the weekly recommendation runs on 2026-11-30
    Then the messages do not mention "Elisa Prado"
    And the messages do not mention "FAPES FLUXO CONTÍNUO CAFÉ"

  Scenario: No research group appears in the message
    When the weekly recommendation runs on 2026-11-30
    Then the messages do not mention "Café Capixaba"
    And the messages do not mention "Estudos de Gênero"
    And the messages do not mention "confirmar titulação"

  Scenario: Changing the campus changes who can be recommended
    Given the campus is "Vitória"
    And a loose recommendation threshold
    When the weekly recommendation runs on 2026-11-30
    Then the message recommends "Fábio Outro" for "VIOLÊNCIA DE GÊNERO"
    And the messages do not mention "Ana Souza"

  Scenario: At most 8 people per edital
    Given 10 more people of the campus working on artificial intelligence
    And a loose recommendation threshold
    When the weekly recommendation runs on 2026-11-30
    Then the message about "INTELIGÊNCIA ARTIFICIAL" recommends at most 8 people

  Scenario: A master is not recommended for an edital that requires a doctorate
    Given the edital "finep_energia" requires "doutorado"
    When the weekly recommendation runs on 2026-11-30
    Then the messages do not mention "ENERGIA RENOVÁVEL"

  Scenario: Short deadlines and closed editais stay out
    When the weekly recommendation runs on 2026-11-30
    Then the messages do not mention "QUE FECHA LOGO"
    And the messages do not mention "CHAMADA ENCERRADA"

  # ---- US3: explanation of the edital and the reason of each person -------------------------

  Scenario: Each edital comes with an explanation and the fixed line
    Given the AI explains the editais and gives the reasons
    When the weekly recommendation runs on 2026-11-30
    Then the message about "VIOLÊNCIA DE GÊNERO" explains "Este edital financia"
    And the message about "VIOLÊNCIA DE GÊNERO" has the fixed line "CNPQ · prazo 20/12/2026 · R$ 500.000,00 · <https://exemplo/cnpq_genero|Ver edital>"

  Scenario: Each person comes with a reason that cites their own evidence
    Given the AI explains the editais and gives the reasons
    When the weekly recommendation runs on 2026-11-30
    Then the line of "Ana Souza" says "Observatório da violência de gênero no ES"
    And the summary says "Porquês: 4 via IA, 0 por evidências"

  Scenario: A reason that cites no evidence of the person falls back to the evidence list
    Given the AI explains the editais and gives the reasons
    And the AI writes a generic reason for "Ana Souza"
    When the weekly recommendation runs on 2026-11-30
    Then the line of "Ana Souza" does not say "ampla experiência"
    And the line of "Ana Souza" says "atua em"

  Scenario: Without AI the message still goes with the fallback
    Given the AI is unavailable
    When the weekly recommendation runs on 2026-11-30
    Then the message about "VIOLÊNCIA DE GÊNERO" explains "Pesquisas sobre violência de gênero contra as mulheres."
    And the line of "Ana Souza" says "atua em"
    And 4 editais are marked as sent

  Scenario: The draft keeps the subject and the gaps for the coordinator
    When the weekly recommendation runs on 2026-11-30
    Then the message about "VIOLÊNCIA DE GÊNERO" starts with "*Assunto:* Oportunidade: CHAMADA CNPQ Nº 38/2026"
    And the message about "VIOLÊNCIA DE GÊNERO" says "responder a este e-mail até [data]"
    And the message about "VIOLÊNCIA DE GÊNERO" says "reunião de articulação em [data/local/link]"

  Scenario: Horizon calls come after the Brazilian editais, each in its own message
    When the weekly recommendation runs on 2026-11-30
    Then the Horizon messages come after the Brazilian ones
    And every Horizon message starts with "*Assunto:* [Horizon Europe – exige consórcio europeu]"

  Scenario: A large first batch is split into numbered parts without cutting a person
    Given 30 extra Brazilian editais and 50 extra Horizon calls about artificial intelligence
    And 10 more people of the campus working on artificial intelligence
    And a loose recommendation threshold
    And the message limit is 1200 characters
    When the weekly recommendation runs on 2026-11-30
    Then every message has at most 1200 characters
    And the split messages are numbered and no person line is cut
    And at most 5 Horizon calls are posted

  # ---- US1: delivery in the Slack channel ---------------------------------------------------

  Scenario: Each new edital is posted as its own message and marked as sent
    When the weekly recommendation runs on 2026-11-30
    Then 4 messages are posted to Slack
    And 4 editais are marked as sent
    And the exit code is 0

  Scenario: Sent editais do not come back and closing ones are reminded
    When the weekly recommendation runs on 2026-11-30
    And the weekly recommendation runs on 2026-12-09
    Then the second run posts only the reminder
    And the reminder mentions "INTELIGÊNCIA ARTIFICIAL"

  Scenario: A week without new editais posts nothing
    When the weekly recommendation runs on 2026-11-30
    And the weekly recommendation runs on 2026-11-30
    Then the second run posts nothing
    And the summary says "Sem editais novos nesta semana"

  Scenario: Without the webhook secret only the preview is shown
    When the weekly recommendation runs on 2026-11-30 without the webhook secret
    Then nothing is posted and the exit code is 0
    And no edital is marked as sent
    And the output says "Slack não configurado (RECOMENDACAO_SLACK_WEBHOOK_URL vazio); envio pulado."

  Scenario: On a branch other than main the delivery is skipped
    When the weekly recommendation runs on 2026-11-30 on the branch "020-recomendacao-slack"
    Then nothing is posted and the exit code is 0
    And no edital is marked as sent
    And the output says "Slack pulado: a branch 020-recomendacao-slack não é a main."

  Scenario: A refusal on the third message keeps the rest for next week and the workflow passes
    Given Slack refuses the third message
    When the weekly recommendation runs on 2026-11-30
    Then 2 messages are posted to Slack
    And 2 editais are marked as sent
    And the exit code is 0
    And the summary says "Envio ao Slack interrompido"

  Scenario: The webhook URL never appears in logs, output or summary
    Given the real Slack client on main whose webhook answers 500 to the second message
    When the weekly recommendation runs on 2026-11-30
    Then the webhook URL appears nowhere
    And the output says "Slack recusou a mensagem (HTTP 500); envio interrompido."

  Scenario: Horizon down without a previous copy sends nothing
    Given the Horizon export is unavailable and there is no previous copy
    When the weekly recommendation runs on 2026-11-30
    Then nothing is posted and the exit code is 1

  Scenario: Without AI quota the editais without vectors wait for next week
    Given the AI quota runs out after the people
    When the weekly recommendation runs on 2026-11-30
    Then nothing is posted and the exit code is 0
    And no edital is marked as sent
