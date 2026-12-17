Feature: Duplicatas e editais relacionados da comunidade
  As someone who consults the portal
  I want each edital shown once, with its amendments inside it
  So that I never see two cards, two deadlines or an amendment alone

  Background:
    Given the portal collection has the real editais of the fixture

  # ---- Edital já publicado (US1) -----------------------------------------------------

  Scenario: A CNPq call published by a university is not published again
    Given a community source lists "Chamada CNPq 38/2026 divulgada pela universidade"
    And the AI reads it as "CHAMADA CNPq Nº 038/2026 - CIENCIA E TECNOLOGIA" from "Conselho Nacional de Desenvolvimento Científico e Tecnológico" until 2027-03-02
    When the community sources flow runs on 2026-12-16
    Then no new edital was published
    And the log says "Já está no portal por CNPq"

  Scenario: Same number with another year or another body is a different edital
    Given a community source lists "Edital FAPES 28/2025 de apoio a pesquisa"
    And the AI reads it as "EDITAL FAPES Nº 28/2025 - APOIO A PESQUISA" from "FAPES" until 2027-05-10
    And a community source lists "Edital UFES 28/2026 de apoio a pesquisa"
    And the AI reads it as "EDITAL Nº 28/2026 - APOIO A PESQUISA" from "UFES" until 2027-05-10
    When the community sources flow runs on 2026-12-16
    Then 2 new editais were published

  Scenario: Same number and year with another deadline is the same edital
    Given a community source lists "Chamada CNPq 38/2026 com prazo prorrogado"
    And the AI reads it as "CHAMADA CNPQ Nº 38/2026" from "CNPq" until 2027-03-20
    When the community sources flow runs on 2026-12-16
    Then no new edital was published
    And the edital "cnpq_38" closes on 2027-03-02

  Scenario: Without a number, body, title and deadline decide
    Given a community source lists "Edital Programa de Investimento em Startups Inovadoras 2a rodada"
    And that page leads to its official edital PDF
    And the AI reads it as "Programa de Investimento em Startups Inovadoras – 2ª Rodada" from "Financiadora de Estudos e Projetos" without a deadline
    And a community source lists "Edital Programa de Investimento em Startups Inovadoras 3a rodada"
    And that page leads to its official edital PDF
    And the AI reads it as "Programa de Investimento em Startups Inovadoras – 3ª Rodada" from "FINEP" without a deadline
    When the community sources flow runs on 2026-12-16
    Then 1 new edital was published
    And the log says "Já está no portal por FINEP"

  Scenario: An edital already brought by the community is not repeated
    Given a community source lists "Edital 3/2026 de apoio a grupos de pesquisa"
    And the AI reads it as "EDITAL Nº 03/2026 - APOIO A GRUPOS DE PESQUISA" from "UFES" until 2027-03-10
    When the community sources flow runs on 2026-12-16
    Then no new edital was published
    And the log says "Já está no portal por indicação da comunidade"

  Scenario: The community fills only the empty fields of the published edital
    Given a community source lists "Edital Programa de Investimento em Startups Inovadoras 2a rodada"
    And that page also lists the document "Regulamento da 2a rodada"
    And that page leads to its official edital PDF
    And the AI reads it as "Programa de Investimento em Startups Inovadoras – 2ª Rodada" from "FINEP" without a deadline
    When the community sources flow runs on 2026-12-16
    Then no new edital was published
    And the edital "finep_startups" has the attachment "Regulamento da 2a rodada"
    And the edital "finep_startups" keeps its name
    And the log says "campos completados pela comunidade: anexos"

  Scenario: A duplicate link is not read again
    Given a community source lists "Chamada CNPq 38/2026 divulgada pela universidade"
    And the AI reads it as "CHAMADA CNPQ Nº 38/2026" from "CNPq" until 2027-03-02
    When the community sources flow runs on 2026-12-16
    And the community sources flow runs on 2026-12-17
    Then the AI was called 0 times on the last run

  Scenario: An unreadable complements index does not block publication
    Given the complements index is unreadable
    And a community source lists "Chamada CNPq 38/2026 divulgada pela universidade"
    And the AI reads it as "CHAMADA CNPQ Nº 38/2026" from "CNPq" until 2027-03-02
    When the community sources flow runs on 2026-12-16
    Then 1 new edital was published
    And the log says "Checagem contra o acervo pulada"

  # ---- Alterações (US2) --------------------------------------------------------------

  Scenario: An amendment that extends the deadline goes into the original edital
    Given a community source lists "Retificação nº 1 do Edital 3/2026"
    And the AI reads it as "RETIFICACAO N 1 DO EDITAL N 3/2026" from "UFES" until 2027-03-20
    When the community sources flow runs on 2026-12-16
    Then no new edital was published
    And the edital "ufes_edital_3_2026" closes on 2027-03-20
    And the edital "ufes_edital_3_2026" has the attachment "RETIFICACAO N 1 DO EDITAL N 3/2026"
    And the log says "Alteração juntada ao edital"

  Scenario: An amendment that does not touch the card fields only adds the document
    Given a community source lists "Errata ao Edital 3/2026 - correção do anexo II"
    And the AI reads it as "ERRATA AO EDITAL N 3/2026" from "UFES" without a deadline
    When the community sources flow runs on 2026-12-16
    Then no new edital was published
    And the edital "ufes_edital_3_2026" closes on 2027-03-10
    And the edital "ufes_edital_3_2026" has the attachment "ERRATA AO EDITAL N 3/2026"

  Scenario: An amendment of an edital outside the portal waits for it
    Given a community source lists "Retificação nº 2 do Edital 7/2026"
    And the AI reads it as "RETIFICACAO N 2 DO EDITAL N 7/2026" from "UFES" until 2027-04-15
    When the community sources flow runs on 2026-12-16
    Then no new edital was published
    And the log says "Alteração de edital fora do portal"

  Scenario: A pending amendment joins the original when it arrives, without AI
    Given a community source lists "Retificação nº 2 do Edital 7/2026"
    And the AI reads it as "RETIFICACAO N 2 DO EDITAL N 7/2026" from "UFES" until 2027-04-15
    When the community sources flow runs on 2026-12-16
    And the UFES "Edital 7/2026" closing on 2027-04-01 is published
    And the community sources flow runs on 2027-01-05
    Then the edital "ufes_edital_7_2026" closes on 2027-04-15
    And the AI was called 0 times on the last run
    And the log says "Alteração pendente juntada ao edital"

  Scenario: An old pending amendment is dropped
    Given a community source lists "Retificação nº 2 do Edital 7/2026"
    And the AI reads it as "RETIFICACAO N 2 DO EDITAL N 7/2026" from "UFES" until 2027-04-15
    And pending amendments last 10 days
    When the community sources flow runs on 2026-12-16
    And the community sources flow runs on 2027-01-05
    Then the log says "Alteração pendente descartada"

  Scenario: An amendment of a CNPq call survives the CNPq rewrite
    Given a community source lists "Retificação da Chamada CNPq nº 38/2026"
    And the AI reads it as "RETIFICACAO DA CHAMADA CNPQ N 38/2026" from "CNPq" until 2027-03-20
    When the community sources flow runs on 2026-12-16
    And the CNPq flow rewrites "cnpq_38" as it reads it
    Then the edital "cnpq_38" closes on 2027-03-20
    And the edital "cnpq_38" has the attachment "RETIFICACAO DA CHAMADA CNPQ N 38/2026"

  Scenario: The complement leaves when the CNPq brings the same document
    Given a community source lists "Retificação da Chamada CNPq nº 38/2026"
    And the AI reads it as "RETIFICACAO DA CHAMADA CNPQ N 38/2026" from "CNPq" until 2027-03-20
    When the community sources flow runs on 2026-12-16
    And the CNPq flow rewrites "cnpq_38" with the amendment among its attachments
    Then the edital "cnpq_38" closes on 2027-03-02
    And the log says "Complemento retirado de"

  Scenario: The same amendment from two sources is attached once
    Given a community source lists "Retificação nº 1 do Edital 3/2026"
    And the AI reads it as "RETIFICACAO N 1 DO EDITAL N 3/2026" from "UFES" until 2027-03-20
    And a community source lists "Retificação nº 1 ao Edital 3/2026 (cópia do campus)"
    And the AI reads it as "RETIFICACAO N 1 DO EDITAL N 3/2026" from "UFES" until 2027-03-20
    When the community sources flow runs on 2026-12-16
    Then the edital "ufes_edital_3_2026" has 1 attachment

  Scenario: A supplementary edital with its own number is an edital
    Given a community source lists "Edital Suplementar FAPESC n.º 66/2025 Programa Horizonte Europa"
    And the AI reads it as "EDITAL SUPLEMENTAR FAPESC N.º 66/2025 PROGRAMA HORIZONTE EUROPA" from "FAPESC" until 2028-06-30
    When the community sources flow runs on 2026-12-16
    Then 1 new edital was published

  # ---- Respostas da indicação (US3) ----------------------------------------------------

  Scenario: A suggestion of a call already on the portal is answered with its source
    Given the portal has a suggestion of "Chamada CNPq 38/2026 divulgada pela universidade"
    And the AI reads it as "CHAMADA CNPQ Nº 38/2026" from "CNPq" until 2027-03-02
    When the community flow runs on 2026-12-16
    Then no new edital was published
    And the suggestion is answered with "✅ Já está no portal por CNPq: https://www.gov.br/cnpq/"
    And the suggestion is closed

  Scenario: A suggestion of an amendment is joined and closed
    Given the portal has a suggestion of "Retificação nº 1 do Edital 3/2026"
    And the AI reads it as "RETIFICACAO N 1 DO EDITAL N 3/2026" from "UFES" until 2027-03-20
    When the community flow runs on 2026-12-16
    Then the suggestion is answered with "✅ Juntado ao edital EDITAL Nº 3/2026 - APOIO A GRUPOS DE PESQUISA como alteração"
    And the suggestion is closed
    And the edital "ufes_edital_3_2026" closes on 2027-03-20

  Scenario: A suggestion of an amendment outside the portal stays open until it is joined
    Given the portal has a suggestion of "Retificação nº 2 do Edital 7/2026"
    And the AI reads it as "RETIFICACAO N 2 DO EDITAL N 7/2026" from "UFES" until 2027-04-15
    When the community flow runs on 2026-12-16
    Then the suggestion is answered with "⏳ É uma alteração de um edital que ainda não está no portal"
    And the suggestion is open
    When the community flow runs on 2026-12-17
    Then the suggestion was answered 1 time
    When the UFES "Edital 7/2026" closing on 2027-04-01 is published
    And the community flow runs on 2027-01-05
    Then the suggestion is answered with "✅ Juntado ao edital EDITAL Nº 7/2026 - APOIO A PROJETOS como alteração"
    And the suggestion is closed
    And the edital "ufes_edital_7_2026" closes on 2027-04-15
