Feature: Fontes da comunidade
  As someone who suggests an edital on the portal
  I want the institution's edital listing page to become a daily source
  So that its next editais reach the portal without a new suggestion

  # ---- Leitura diária (US2) -------------------------------------------------

  Scenario: Only the new link of a registered source goes to the AI and is published with its origin
    Given the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_simples.html"
    And all its links but the last are already processed and one of them was refused recently
    When the community sources flow runs on 2026-12-10
    Then the AI was called 1 time
    And 1 edital is published from the community source "https://www.ufmg.br/prpq/editais/"
    And the source "https://www.ufmg.br/prpq/editais/" has 0 failing days and was read on 2026-12-10

  Scenario: An off-topic link is refused without AI
    Given the active community source "https://www.exemplo.edu.br/editais/" of "INSTITUTO EXEMPLO" lists one link to a public exam notice
    When the community sources flow runs on 2026-12-10
    Then the AI was not called
    And the link "https://www.exemplo.edu.br/editais/concurso-12-2026.pdf" is refused with "fora do tema: concurso público"

  Scenario: A closed edital is refused and stays out of the AI for a year
    Given the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_simples.html"
    And all its links but the last are already processed
    And the AI reads every edital as closed on 2026-11-30
    When the community sources flow runs on 2026-12-10
    Then nothing is published
    And the last link of the page is refused with "prazo encerrado" until 2027-12-10
    When the community sources flow runs again on 2026-12-17
    Then the AI was called 1 time

  Scenario: The hint of the source limits the candidates
    Given the active community source "https://prppg.ufes.br/editais" of "UNIVERSIDADE FEDERAL DO ESPÍRITO SANTO" shows "lista_com_dica.html"
    And the source has the CSS hint "div.editais"
    When the community sources flow runs on 2026-12-10
    Then the AI was called 1 time
    And only links with "pibiti_2026_2027" were read

  Scenario: A page built by JavaScript is read with the browser
    Given the active community source "https://fapemig.br/pt/chamadas_abertas_oportunidades_fapemig/" of "FAPEMIG" shows "lista_js_vazia.html"
    And the browser shows 2 edital links on that page
    When the community sources flow runs on 2026-12-10
    Then the AI was called 2 times
    And the source "https://fapemig.br/pt/chamadas_abertas_oportunidades_fapemig/" has 0 failing days and was read on 2026-12-10

  Scenario: The listing is followed to the next pages up to the limit
    Given the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_paginada.html"
    And the page "https://www.ufmg.br/prpq/editais/page/2/" shows "lista_paginada_p2.html"
    And the limit of following pages is 1
    And the cap per source is 10
    When the community sources flow runs on 2026-12-10
    Then the flow reports 6 candidate links
    And the AI was called 6 times
    And the page "https://www.ufmg.br/prpq/editais/page/3/" was not fetched

  # ---- Saúde (US5) -------------------------------------------------------------

  Scenario: A source that is down shows Atenção, counts the day and does not stop the others
    Given the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_simples.html"
    And the active community source "https://prppg.ufes.br/editais" of "UNIVERSIDADE FEDERAL DO ESPÍRITO SANTO" is down
    When the community sources flow runs on 2026-12-10
    Then the runner marks the flow as "Atenção" with "Fontes com falha: prppg.ufes.br (rede)."
    And the source "https://prppg.ufes.br/editais" has 1 failing days
    And 5 editais are published

  Scenario: A page without edital links counts as a failure
    Given the active community source "https://fapemig.br/pt/chamadas_abertas_oportunidades_fapemig/" of "FAPEMIG" shows "lista_js_vazia.html"
    And the browser is turned off
    When the community sources flow runs on 2026-12-10
    Then the runner marks the flow as "Atenção" with "Fontes com falha: fapemig.br (sem links)."
    And the source "https://fapemig.br/pt/chamadas_abertas_oportunidades_fapemig/" has 1 failing days

  Scenario: A source that works again resets the counter
    Given the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_simples.html"
    And the source has 5 failing days, the last one on 2026-12-09
    When the community sources flow runs on 2026-12-10
    Then the source "https://www.ufmg.br/prpq/editais/" has 0 failing days and was read on 2026-12-10

  Scenario: Fourteen failing days in a row disable the source
    Given the active community source "https://prppg.ufes.br/editais" of "UNIVERSIDADE FEDERAL DO ESPÍRITO SANTO" is down
    And the source has 13 failing days, the last one on 2026-12-09
    And the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_simples.html"
    When the community sources flow runs on 2026-12-10
    Then the source "https://prppg.ufes.br/editais" is disabled with "14 dias seguidos com falha (rede: ConnectionError)"
    And the runner marks the flow as "Atenção" with "Fontes desativadas: prppg.ufes.br."
    And 5 editais are published

  Scenario: A second run on the same day does not count another failing day
    Given the active community source "https://prppg.ufes.br/editais" of "UNIVERSIDADE FEDERAL DO ESPÍRITO SANTO" is down
    When the community sources flow runs on 2026-12-10
    And the community sources flow runs again on 2026-12-10
    Then the source "https://prppg.ufes.br/editais" has 1 failing days

  Scenario: A source set back to active is read with the counter reset
    Given the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_simples.html"
    And the source was disabled on 2026-11-30 after 14 failing days and set back to active by hand
    When the community sources flow runs on 2026-12-10
    Then the source "https://www.ufmg.br/prpq/editais/" has 0 failing days and was read on 2026-12-10
    And the source "https://www.ufmg.br/prpq/editais/" is active

  Scenario: A source whose domain got its own collector is disabled
    Given the active community source "https://fapes.es.gov.br/editais" of "FAPES" shows "lista_simples.html"
    When the community sources flow runs on 2026-12-10
    Then the source "https://fapes.es.gov.br/editais" is disabled with "coberto por fonte própria"
    And the page "https://fapes.es.gov.br/editais" was not fetched

  Scenario: An unreadable registry fails the flow and is not rewritten
    Given the community source registry is unreadable
    When the community sources flow runs as a script
    Then the script exits with code 1
    And the registry file is unchanged

  Scenario: An empty registry is normal
    When the community sources flow runs on 2026-12-10
    Then the runner marks the flow as "Sucesso" with "Nenhuma fonte da comunidade ativa."

  # ---- Custo (US6) --------------------------------------------------------------

  Scenario: Only the cap per source is read and the rest waits outside the indexes
    Given the active community source "https://www.exemplo.edu.br/editais/" of "INSTITUTO EXEMPLO" lists 12 new editais
    And the cap per source is 5
    When the community sources flow runs on 2026-12-10
    Then the AI was called 5 times
    And 7 links of "https://www.exemplo.edu.br/editais/" are in neither index
    And the runner marks the flow as "Atenção" with "7 links novos ficaram para a próxima execução (teto)."

  Scenario: The cap per run is shared and the source left out comes first the next day
    Given the active community source "https://a.exemplo.edu.br/editais/" of "INSTITUTO A" lists 4 new editais
    And the active community source "https://b.exemplo.edu.br/editais/" of "INSTITUTO B" lists 4 new editais
    And the cap per run is 5
    When the community sources flow runs on 2026-12-10
    Then the AI was called 5 times
    And the runner marks the flow as "Atenção" with "3 links novos ficaram para a próxima execução (teto)."
    When the community sources flow runs again on 2026-12-11
    Then the first page fetched on the last run was "https://b.exemplo.edu.br/editais/"

  Scenario: With the AI quota exhausted, new links are deferred as today
    Given the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_simples.html"
    And all its links but the last are already processed
    And the AI quota is exhausted
    When the community sources flow runs on 2026-12-10
    Then nothing is published
    And 1 links of "https://www.ufmg.br/prpq/editais/" are in neither index
    And the runner marks the flow as "Atenção" with "adiados por limite da IA"

  # ---- Promoção (US1) -----------------------------------------------------------

  Scenario: A published suggestion with the listing page becomes an active source
    Given the portal has the suggestion 21 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf" with the listing page "https://www.ufmg.br/prpq/editais/"
    And the page "https://www.ufmg.br/prpq/editais/" shows "lista_simples.html"
    When the community flow runs on 2026-12-10
    Then the source "https://www.ufmg.br/prpq/editais/" is active, found by "formulario" from suggestion 21 on 2026-12-10
    And the AI confirmed 1 page
    And suggestion 21 is answered with "📡 A partir de agora o portal acompanha os editais de UNIVERSIDADE FEDERAL DE MINAS GERAIS em https://www.ufmg.br/prpq/editais/."
    When the community sources flow runs on 2026-12-10
    Then the source "https://www.ufmg.br/prpq/editais/" has 0 failing days and was read on 2026-12-10
    And the AI was called 6 times

  Scenario: A refused suggestion creates no source
    Given the portal has the suggestion 21 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf" with the listing page "https://www.ufmg.br/prpq/editais/"
    And the page "https://www.ufmg.br/prpq/editais/" shows "lista_simples.html"
    And the AI reads every edital as closed on 2026-11-30
    When the community flow runs on 2026-12-10
    Then no community source is registered
    And the AI confirmed 0 pages

  Scenario: A page that the AI says is not an edital list creates no source
    Given the portal has the suggestion 21 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf" with the listing page "https://www.ufmg.br/prpq/editais/"
    And the page "https://www.ufmg.br/prpq/editais/" shows "lista_simples.html"
    And the AI says no page is an edital list
    When the community flow runs on 2026-12-10
    Then no community source is registered
    And suggestion 21 is answered with "✅ Publicado no portal" and no monitoring line

  Scenario: A news page given in the form is dropped before the AI
    Given the portal has the suggestion 21 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf" with the listing page "https://www.ufmg.br/prpq/noticia/chamada/"
    And the page "https://www.ufmg.br/prpq/noticia/chamada/" shows "noticia.html"
    When the community flow runs on 2026-12-10
    Then no community source is registered
    And the AI confirmed 0 pages
    And suggestion 21 is answered with "✅ Publicado no portal" and no monitoring line

  # ---- Dedução (US3) -------------------------------------------------------------

  Scenario: The listing page is deduced from the edital link
    Given the portal has the suggestion 21 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf" without the listing page
    And the page "https://www.ufmg.br/prpq/" shows "home_instituicao.html"
    And the page "https://www.ufmg.br/prpq/editais/?o=aberto" shows "lista_simples.html"
    When the community flow runs on 2026-12-10
    Then the source "https://www.ufmg.br/prpq/editais/?o=aberto" is active, found by "deducao" from suggestion 21 on 2026-12-10
    And the AI confirmed 1 page
    And suggestion 21 is answered with "📡 A partir de agora o portal acompanha os editais de"

  Scenario: Without a confirmed candidate no source is created and nothing is promised
    Given the portal has the suggestion 21 of "INSTITUTO EXEMPLO" for "https://www.exemplo.edu.br/editais/2026/edital-3.pdf" without the listing page
    When the community flow runs on 2026-12-10
    Then no community source is registered
    And the AI confirmed 0 pages
    And suggestion 21 is answered with "✅ Publicado no portal" and no monitoring line

  Scenario: The confirmations per suggestion are capped
    Given the portal has the suggestion 21 of "INSTITUTO EXEMPLO" for "https://www.exemplo.edu.br/editais/2026/edital-3.pdf" without the listing page
    And the pages "https://www.exemplo.edu.br/editais/2026/" and "https://www.exemplo.edu.br/editais/" list the indicated edital among 3 editais
    And the AI says no page is an edital list
    And the cap of confirmations is 1
    When the community flow runs on 2026-12-10
    Then no community source is registered
    And the AI confirmed 1 page

  Scenario: The closest directory that lists the edital becomes the source
    Given the portal has the suggestion 21 of "INSTITUTO EXEMPLO" for "https://www.exemplo.edu.br/editais/2026/edital-3.pdf" without the listing page
    And the pages "https://www.exemplo.edu.br/editais/2026/" and "https://www.exemplo.edu.br/editais/" list the indicated edital among 3 editais
    When the community flow runs on 2026-12-10
    Then the source "https://www.exemplo.edu.br/editais/2026/" is active, found by "deducao" from suggestion 21 on 2026-12-10
    And the AI confirmed 1 page

  Scenario: A news page that points to the edital is not confirmed
    Given the portal has the suggestion 21 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/noticia/edital-23-2026.pdf" without the listing page
    And the page "https://www.ufmg.br/prpq/noticia/" is a news page that points to the indicated edital
    When the community flow runs on 2026-12-10
    Then no community source is registered
    And the AI confirmed 0 pages

  # ---- Travas (US4) ------------------------------------------------------------------

  Scenario: A suggestion from a domain with its own collector creates no source
    Given the portal has the suggestion 21 of "FAPES" for "https://fapes.es.gov.br/edital-10-2026.pdf" with the listing page "https://fapes.es.gov.br/editais"
    And the page "https://fapes.es.gov.br/editais" shows "lista_simples.html"
    When the community flow runs on 2026-12-10
    Then no community source is registered
    And the AI confirmed 0 pages

  Scenario: A page already registered is not registered again
    Given the active community source "https://www.ufmg.br/prpq/editais/" of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" shows "lista_simples.html"
    And the portal has the suggestion 22 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/wp-content/uploads/2026/12/Edital-12_2026-PIBIC.pdf" with the listing page "https://www.ufmg.br/prpq/editais"
    When the community flow runs on 2026-12-10
    Then the registry has 1 community source
    And the AI confirmed 0 pages

  Scenario: Over the weekly cap the source waits and is activated the next week with a comment
    Given the weekly cap of new sources is 1 and one source was activated on 2026-12-08
    And the portal has the suggestion 21 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf" with the listing page "https://www.ufmg.br/prpq/editais/"
    And the page "https://www.ufmg.br/prpq/editais/" shows "lista_simples.html"
    When the community flow runs on 2026-12-10
    Then the source "https://www.ufmg.br/prpq/editais/" is pending with "teto semanal"
    And suggestion 21 is answered with "✅ Publicado no portal" and no monitoring line
    When the community flow runs again on 2026-12-14
    Then the source "https://www.ufmg.br/prpq/editais/" is pending with "teto semanal"
    When the community flow runs again on 2026-12-15
    Then the source "https://www.ufmg.br/prpq/editais/" is active
    And suggestion 21 is answered with "📡 A partir de agora o portal acompanha os editais de UNIVERSIDADE FEDERAL DE MINAS GERAIS em https://www.ufmg.br/prpq/editais/."

  Scenario: A source pending because the AI was out of quota is confirmed and activated later
    Given the portal has the suggestion 21 of "UNIVERSIDADE FEDERAL DE MINAS GERAIS" for "https://www.ufmg.br/prpq/wp-content/uploads/2026/09/Edital-08_2026-PROBIC.docx.pdf" with the listing page "https://www.ufmg.br/prpq/editais/"
    And the page "https://www.ufmg.br/prpq/editais/" shows "lista_simples.html"
    And the AI confirmation is out of quota
    When the community flow runs on 2026-12-10
    Then the source "https://www.ufmg.br/prpq/editais/" is pending with "IA indisponível"
    When the AI quota comes back
    And the community flow runs again on 2026-12-11
    Then the source "https://www.ufmg.br/prpq/editais/" is active
    And suggestion 21 is answered with "📡 A partir de agora o portal acompanha os editais de"
