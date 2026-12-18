Feature: MCTI as an own source
  As the people who look for editais in the portal
  I want the calls that only the MCTI publishes, read from the ministry news with the official document
  So that they show up without duplicating the CNPq and Finep calls that already come from their own sources

  # Real pages saved on 17/12/2026 (tests/fixtures/mcti/LEIAME.md); today is 2026-12-17.

  # ---- US4: only recent news, visible in the operation --------------------------------------

  Scenario: Reading stops at the first news item older than the window
    Given the real MCTI listing pages
    When the MCTI source reads the news
    Then 2 listing pages were opened
    And the summary line says "janela: 47 notícias"

  Scenario: A shorter window reads less
    Given the real MCTI listing pages
    And MCTI_JANELA_MESES is 1
    When the MCTI source reads the news
    Then the summary line says "janela: 30 notícias"

  Scenario: News that is not about an edital is never opened
    Given the sample MCTI listing
    When the MCTI source reads the news
    Then the news "Mulheres vencem as três categorias do Prêmio Jovem Cientista 2026 com pesquisas em inteligência artificial" was not opened
    And the news "Embrapii lança edital de até R$ 81 milhões para apoiar tecnologias de baixo carbono nos setores de aço e cimento" was opened

  Scenario: A listing without items is reported as a layout failure
    Given an MCTI listing page without news items
    When the MCTI source reads the news
    Then nothing is read and the listing count is 0

  Scenario: A network failure on the listing is reported and returns nothing
    Given the MCTI site is down
    When the MCTI source reads the news
    Then nothing is read and the listing count is 0
    And the log says "rede: listagem do MCTI indisponível"

  # ---- US1: editais that only the MCTI publishes ------------------------------------------------

  Scenario: A partner call page is read through its PDF
    Given the sample MCTI listing
    When the MCTI source reads the news
    Then an MCTI edital comes from "embrapii.org.br/chamadas-publicas/chamada-interna-no-03"
    And that edital has the agency "MCTI" and the text "Chamada Interna 03/2026"
    And that edital lists the attachment "storage.googleapis.com/uploads-site-embrapii"

  Scenario: A PDF published on Google Drive is downloaded as the edital
    Given the sample MCTI listing
    When the MCTI source reads the news
    Then an MCTI edital comes from "drive.google.com/file/d/1W11h5dleqyV211i8hiT1nHS6KHKg2SX-"
    And the document was downloaded from "https://drive.google.com/uc?export=download&id=1W11h5dleqyV211i8hiT1nHS6KHKg2SX-"
    And that edital has the agency "MCTI" and the text "GRANIOTER"

  Scenario: A unit page that lists many editais creates nothing
    Given the sample MCTI listing
    When the MCTI source reads the news
    Then no MCTI edital comes from "gov.br/inma"
    And the log says "tratada como lista"

  Scenario: A document already processed is not read again
    Given the sample MCTI listing
    And the Granioter document was already processed
    When the MCTI source reads the news
    Then no MCTI edital comes from "drive.google.com"
    And the summary line says "já lidos: 1"

  Scenario: The cap of documents per run leaves the rest for the next day
    Given the sample MCTI listing
    And MCTI_MAX_EDITAIS is 1
    When the MCTI source reads the news
    Then 1 MCTI editais are read
    And the summary line says "acima do teto: 2"

  # ---- US2: nothing duplicated with CNPq and Finep ---------------------------------------------

  Scenario: CNPq and Finep calls are skipped before any download
    Given the sample MCTI listing
    When the MCTI source reads the news
    Then the news "MCTI abre edital de R$ 50 milhões para fortalecer a Rede Nacional de Métodos Alternativos" is skipped as "executada pelo CNPq"
    And the news "Edital de R$ 300 milhões apoia empresas no desenvolvimento de tecnologias digitais avançadas" is skipped as "executada pela Finep"
    And the news "Cooperação Brasil-Noruega seleciona projetos em energia, petróleo offshore e transporte marítimo verde" is skipped as "executada pela Finep"
    And the news "CNPq investe R$ 4 milhões contra violência de gênero" is skipped as "executada pelo CNPq"
    And no document was downloaded from "cnpq" or "finep"

  Scenario: Skipped news is not opened again while it is in the rejection index
    Given the sample MCTI listing
    And the CNPq/MCTI 11/2026 news is in the rejection index
    When the MCTI source reads the news
    Then the news "MCTI abre edital de R$ 50 milhões para fortalecer a Rede Nacional de Métodos Alternativos" was not opened

  Scenario: An MCTI call already in the collection is not duplicated
    Given the sample MCTI listing
    And the collection already has the Granioter Acelera 2026 call from another source
    When the MCTI flow runs with the AI reading the documents
    Then the Granioter call is still a single file in the collection
    And the new MCTI editais are saved with the source key mcti

  # ---- US3: news without an edital creates nothing ---------------------------------------------

  Scenario: A news item without an edital link creates nothing and comes back next time
    Given the sample MCTI listing
    When the MCTI source reads the news
    Then the log says "sem link do edital: MCTI anuncia R$ 1,1 bilhão para infraestrutura de pesquisa no Brasil"
    And the news "MCTI anuncia R$ 1,1 bilhão para infraestrutura de pesquisa no Brasil" is not in the rejection index

  Scenario: The same news item with the link added is read on the next run
    Given the sample MCTI listing
    And the infrastructure news now links to "https://www.gov.br/mcti/pt-br/arquivos/edital-proinfra-2026.pdf"
    When the MCTI source reads the news
    Then an MCTI edital comes from "edital-proinfra-2026.pdf"

  Scenario: A document that does not open is not published as continuous flow
    Given the sample MCTI listing
    And the Google Drive is down
    When the MCTI source reads the news
    Then the edital from "drive.google.com" has the read failure "download falhou"
    And after the transform no MCTI edital is published as continuous flow
