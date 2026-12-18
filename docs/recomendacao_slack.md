# Recomendação semanal de editais no Slack (specs 012 e 020)

Toda segunda, por volta das 08:00 de Brasília, o workflow **Weekly Recommendations**
(`run_recomendacao_weekly.yml`) posta num canal próprio do Slack os editais abertos ainda não
recomendados.

Cada edital vira **uma mensagem**, escrita como rascunho de e-mail para a Diretoria de Pesquisa
revisar e encaminhar aos docentes. A mensagem diz:
- o que o edital financia e para quem serve;
- quem do campus combina com ele, e por quê.

## De onde vêm os dados

- **Pessoas**: vêm do [Horizon ETL](https://github.com/ifesserra-lab/horizon_etl). Todo sábado ele
  publica o arquivo público `data/exports/exports_canonical.zip`. Daqui se usam
  `researchers_only_canonical.json` e `initiatives_canonical.json`.
  - **Campus**: só pessoas do campus configurado (`RECOMENDACAO_CAMPUS`, padrão Serra). Quem não tem
    campus fica de fora.
  - **Só quem tem Lattes** (resumo ou formação no Lattes). Quem não tem é ignorado e aparece por nome no
    resumo da execução. Em 17/12/2026, os 4 casos eram erro de cadastro no Horizon.
  - **Titulação**: a maior formação **concluída** no Lattes.
  - **Perfil**: só o que é da própria pessoa: áreas do Lattes, áreas e descrições dos projetos dela,
    resumo, formação, títulos de projetos, artigos e orientações. **Grupos de pesquisa não entram**
    (spec 020): não dão temas a ninguém e não são indicados.
  - **Reserva**: uma cópia reduzida fica em `registry/horizon_researchers_serra.json`, para quando o
    download falha.
- **Editais**: os abertos de `data/output/`, com a `elegibilidade` da spec 011.

## Como escolhe

1. **Filtros**: o edital está aberto e o prazo é daqui a 3 dias ou mais, ou ele é de fluxo contínuo. A
   titulação da pessoa tem de ser igual ou maior que a exigida.
2. **Semelhança**: o cosseno entre o vetor do edital e o do perfil. Os vetores vêm dos embeddings do
   Gemini (`gemini-embedding-001`, nível gratuito), com cache em `registry/embeddings_cache.json`.
3. **Centragem**: da semelhança tiram-se a média da pessoa (contra todos os editais abertos) e a média
   do edital. Assim, perfis "parecidos com tudo" não aparecem em todo edital.
4. **Limite**: a semelhança bruta precisa ser ≥ `RECOMENDACAO_LIMITE_MINIMO`, e a centrada ≥
   `RECOMENDACAO_DESVIOS` × o desvio das centradas do edital.
5. **Evidência**: só entra quem tem algo concreto e próprio em comum com o edital:
   - uma área com pelo menos metade das palavras no texto do edital;
   - um projeto com palavras em comum;
   - um artigo com palavras em comum.
6. **Escolha**: as `RECOMENDACAO_MAX_PROFESSORES` (padrão 8) pessoas com maior semelhança.

## A mensagem (rascunho de e-mail)

O formato completo está em `specs/020-recomendacao-slack/contracts/slack_message.md`.

```text
*Assunto:* Oportunidade FAPES: Edital FAPES Nº 40/2026 – Inteligência Artificial

Prezados professores e professoras,

<explicação: 2–3 frases sobre o que o edital financia e para quem serve>
FAPES · prazo 15/12/2026 · R$ 500.000,00 · Ver edital

Um levantamento no Horizon ... identificou docentes do campus Serra que poderiam compor a proposta:
• *Nome* (Doutorado em Computação) – <por que essa pessoa combina com o edital>

A lista não é fechada. ...
Quem tiver interesse ... até [data] ... reunião de articulação em [data/local/link].

Página da chamada / Horizon / Dúvidas
Atenciosamente, <assinatura>
```

- **Explicação e porquês**: um único pedido à IA por edital (Gemini, nível gratuito). A IA recebe o
  texto do edital e, para cada pessoa, só as evidências dela (projetos com papel e período, artigos e
  áreas).
  - **Porquê**: só é aceito se citar uma dessas evidências: um título inteiro, um trecho de 5 ou mais
    palavras seguidas de um título ou uma área inteira. Também precisa ter no máximo 2 frases e 320
    caracteres. Se não passar, a pessoa aparece com a lista de evidências ("atua em …; coordena "…"
    (2023–2025)").
  - **Valor**: só entra se o número aparecer no texto de origem.
  - **E-mail de dúvidas**: só entra se aparecer literalmente no texto de origem.
- **Contingência**: sem chave, sem cota ou com resposta inválida, a mensagem sai assim mesmo. A
  explicação vem do começo da descrição já coletada e os porquês vêm das evidências.
- **Documento principal**: quando a descrição coletada é pobre e há PDF nos anexos, o texto é lido sob
  demanda (`edital_enricher.py`).
- **Lacunas**: `[data]` e `[data/local/link]` ficam no texto para o coordenador preencher antes de
  encaminhar.
- **Horizon Europe**: até `RECOMENDACAO_MAX_HORIZON` chamadas (padrão 5), depois dos editais
  brasileiros. O assunto começa com `[Horizon Europe – exige consórcio europeu]`.
- **Lembrete**: os editais já recomendados que fecham nos próximos `RECOMENDACAO_LEMBRETE_DIAS` dias
  (padrão 7) vão numa mensagem curta no fim.
- **Tamanho**: uma mensagem acima de `RECOMENDACAO_SLACK_LIMITE_CARACTERES` (padrão 3.900) é dividida
  entre blocos, sem cortar o bloco de uma pessoa, com `(parte i/n)`.
- **Escape**: `&`, `<` e `>` vindos dos dados são escapados. Nada vira menção (`<!channel>`) nem link
  falso.
- **Semana sem editais novos**: nada é postado.

## Envio ao Slack

O envio usa um Incoming Webhook, do mesmo jeito do aviso do horizon_etl:

- O webhook vem do segredo **`RECOMENDACAO_SLACK_WEBHOOK_URL`** e nunca aparece em log, saída ou
  resumo.
- O fluxo **só envia a partir da `main`** (`GITHUB_REF_NAME`). Em outro branch, ou rodando local, só
  mostra a prévia, com o aviso `Slack pulado: a branch X não é a main.`
- **Sem o segredo**: a saída mostra
  `::warning::Slack não configurado (RECOMENDACAO_SLACK_WEBHOOK_URL vazio); envio pulado.` e o fluxo
  só mostra a prévia.
- **Falha do Slack** (recusa HTTP ou sem resposta em 15 s):
  - os envios param;
  - só os editais com todas as partes aceitas ficam em `registry/recomendacoes_enviadas.json`;
  - o resto volta na semana seguinte;
  - o workflow **não falha**: a falha aparece como `::warning::` e no resumo da execução.
- **Código de saída 1**: só quando o Horizon está fora do ar e não há reserva.

### Configurar o canal

1. Quem administra o Slack cria o canal e um app com **Incoming Webhooks** apontando para ele.
2. Cadastrar a URL do webhook como o segredo `RECOMENDACAO_SLACK_WEBHOOK_URL` do repositório
   (Settings → Secrets and variables → Actions).
3. Disparar o workflow manualmente na `main` e conferir o canal e o resumo da execução.

## Rodar

```bash
# Prévia local (nunca envia: sem GITHUB_REF_NAME=main)
python -m src.flows.recommend_flow
```

O resumo da execução no GitHub mostra:
- quantas pessoas foram carregadas, e os nomes ignorados sem Lattes;
- os editais recomendados;
- as explicações e os porquês feitos pela IA e pela contingência;
- os vetores novos e os pendentes por cota;
- as mensagens e as partes;
- o motivo de pulo ou de falha, quando houver.

## Variáveis

| Variável | Padrão | Uso |
|---|---|---|
| `RECOMENDACAO_SLACK_WEBHOOK_URL` | — | Incoming Webhook do canal; sem ele, modo prévia |
| `RECOMENDACAO_CAMPUS` | `Serra` | campus das pessoas |
| `RECOMENDACAO_LIMITE_MINIMO` | `0.6` | piso da semelhança bruta |
| `RECOMENDACAO_DESVIOS` | `1.5` | desvios-padrão acima de zero, na semelhança centrada |
| `RECOMENDACAO_MAX_PROFESSORES` | `8` | pessoas por edital |
| `RECOMENDACAO_MAX_HORIZON` | `5` | chamadas Horizon Europe por semana |
| `RECOMENDACAO_PRAZO_MINIMO_DIAS` | `3` | prazo mínimo |
| `RECOMENDACAO_LEMBRETE_DIAS` | `7` | janela do lembrete |
| `RECOMENDACAO_SLACK_LIMITE_CARACTERES` | `3900` | tamanho máximo de cada mensagem |
| `RECOMENDACAO_PORTAL_URL` | `https://ifesserra-lab.github.io/portal_edital/` | link do Portal de Editais no fim de toda mensagem e do lembrete |
| `RECOMENDACAO_HORIZON_URL` | `https://ifesserra-lab.github.io/horizon/` | link público do observatório |
| `RECOMENDACAO_ASSINATURA_NOME` | `Paulo Sérgio dos Santos Júnior` | nome na assinatura (vazio omite) |
| `RECOMENDACAO_ASSINATURA_SETOR` | `Diretoria de Pesquisa, Pós-Graduação e Extensão – Campus Serra` | setor na assinatura (vazio omite) |
| `RECOMENDACAO_ASSINATURA_EMAIL` | `dppge.serra@ifes.edu.br` | e-mail na assinatura (vazio omite) |
| `HORIZON_EXPORT_URL` | zip no GitHub | origem das pessoas |

## Privacidade

As mensagens levam só o nome, a titulação e títulos acadêmicos que já são públicos no Horizon ETL, e vão
para um canal restrito. Nada é enviado a pessoas individualmente.


## Tudo em português, menos o título (ajuste de 18/12/2026)

A primeira execução real (18/12/2026) mostrou os editais do Horizon Europe com termos em inglês. Desde então:

- **O título do edital fica no nome original**; todo o resto da mensagem é em português do Brasil.
- **Pedido à IA**: exige português e traduz as áreas e os termos do programa; para o Horizon, o pedido já
  leva as áreas traduzidas (`areas_em_portugues`). Ficam no original só nomes próprios (Horizon Europe, ERC,
  EIC, EIT, MSCA).
- **Checagem**: a explicação ou o porquê da IA que ainda tiver uma área do Horizon em inglês é recusado
  (log `termos do Horizon em inglês`); vale a contingência, como nas outras recusas.
- **Contingência sem IA**: a explicação do Horizon é montada pelas áreas traduzidas por uma tabela fixa
  (`src/recommendation/horizon_terms.py`, as 69 áreas presentes no acervo em 18/12/2026). Área fora da
  tabela fica de fora, nunca em inglês; o tipo da chamada ("DIGITAL", "ENERGY"…) não aparece.
- **Link do portal**: toda mensagem (e o lembrete) termina com `Portal de Editais:
  https://ifesserra-lab.github.io/portal_edital/`, junto de "Página da chamada" e "Horizon".
