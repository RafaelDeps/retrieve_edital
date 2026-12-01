Feature: PDF sem texto lido como imagem pela IA (spec 013)
  Como quem procura oportunidades de fomento
  Quero que o edital escaneado também ganhe prazo
  Para que ele não fique preso num erro de leitura que se repete para sempre

  Scenario: PDF escaneado com o arquivo em mãos sai com prazo
    Given um edital com um PDF escaneado de 3 páginas
    When o normalizador processa o edital em 2026-12-01
    Then o edital sai com encerramento em 2026-12-15
    And a IA recebeu o PDF inteiro numa chamada só
    And 1 documento foi lido como imagem

  Scenario: PDF com texto suficiente segue o caminho de hoje
    Given um edital com um PDF com texto suficiente
    When o normalizador processa o edital em 2026-12-01
    Then o edital sai com encerramento em 2026-12-15
    And a IA recebeu só o texto
    And 0 documento foi lido como imagem

  Scenario: PDF meio escaneado vai para a leitura visual
    Given um edital com um PDF de 4 páginas e só a capa com texto
    When o normalizador processa o edital em 2026-12-01
    Then a IA recebeu o PDF inteiro numa chamada só
    And 1 documento foi lido como imagem

  Scenario: Aviso de encerramento na página encerra o edital sem a IA
    Given a página real da CAPES "programa_aurora" pelo Jina, com o original com texto e as alterações sem texto
    And a página ainda traz o aviso de encerramento
    When o item da CAPES é lido e transformado em 2026-12-01
    Then o item é recusado como "encerrado pelo aviso da página"
    And a IA foi chamada 0 vezes
    And nenhum documento foi baixado

  # Os cenários abaixo usam a página do Aurora sem o aviso (como antes de 16/11/2026).
  Scenario: Aurora pelo Jina: as alterações escaneadas vão como link
    Given a página real da CAPES "programa_aurora" pelo Jina, com o original com texto e as alterações sem texto
    When o item da CAPES é lido e transformado em 2026-12-01
    Then o edital sai com encerramento em 2026-12-15
    And a IA recebeu numa chamada só os links das 2 alterações
    And o texto enviado marca "(lido como imagem: link 1)" e "(lido como imagem: link 2)"
    And 2 documento foi lido como imagem

  Scenario: Original sem texto pelo Jina vai como link
    Given a página real da CAPES "programa_aurora" pelo Jina, com todos os documentos sem texto
    When o item da CAPES é lido e transformado em 2026-12-01
    Then o edital sai com encerramento em 2026-12-15
    And a IA recebeu numa chamada só os links dos 3 documentos

  Scenario: Busca pelo link falhando vira erro de leitura sem derrubar o lote
    Given a página real da CAPES "programa_aurora" pelo Jina, com o original com texto e as alterações sem texto
    And a IA não consegue buscar os links
    When o item da CAPES é lido e transformado em 2026-12-01 junto com outro edital
    Then o item da CAPES vira DocumentReadError
    And o outro edital é publicado

  Scenario: PDF escaneado acima de 60 páginas vira erro de leitura
    Given um lote com 1 PDF escaneado de 61 páginas
    When o lote é transformado em 2026-12-01
    Then 1 item vira DocumentReadError
    And a IA foi chamada 0 vezes

  Scenario: PDF escaneado acima do teto de tamanho vira erro de leitura
    Given o teto de 1 MB por documento
    And um lote com 1 PDF escaneado de 2 MB
    When o lote é transformado em 2026-12-01
    Then 1 item vira DocumentReadError
    And a IA foi chamada 0 vezes

  Scenario: O 11º documento da execução fica para a próxima
    Given um lote com 11 PDFs escaneados de 1 página
    When o lote é transformado em 2026-12-01
    Then 10 editais saem com prazo
    And 1 item vira DocumentReadError
    And o [flow-stats] mostra leitura_visual=10
    And o runner anota "10 documento(s) lido(s) como imagem." sem Atenção

  Scenario: Cota esgotada adia o item da leitura visual
    Given um lote com 1 PDF escaneado de 3 páginas
    And a cota diária da IA está esgotada
    When o lote é transformado em 2026-12-01
    Then o item é adiado
    And 0 documento foi lido como imagem
