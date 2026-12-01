# Contract: Mensagem Editorial de Recomendação no Telegram

**Feature**: `001-rich-telegram-recommendations`  
**Channel**: Telegram Bot API (`parse_mode=HTML`, `disable_web_page_preview=true`)  
**Max message length**: `3900` caracteres por parte (folga segura abaixo do limite de `4096` do Telegram)

## 1. Estrutura da Unidade Editorial (1 por novo edital recomendado)

Cada novo edital recomendado (brasileiro ou Horizon Europe) é enviado como uma unidade editorial independente, nunca misturada com outro edital na mesma mensagem. Todo texto vindo de dados externos passa por `html.escape(..., quote=False)` (e `quote=True` em atributos `href`).

```text
<b>Subject: {subject}</b>

Prezados professores e professoras,

{resumo_executivo}

[SE linhas não vazio:]
A chamada tem as seguintes linhas:
• {linha.titulo} ({linha.detalhes})
...

{aderencia_campus} Um levantamento no Horizon, o observatório de pesquisa do Ifes ({horizon_url}), identificou docentes e grupos do campus que poderiam compor a proposta:

• {professor.nome} – {evidencia_factual_projetos_ou_atuacao}
...
• {grupo.sigla_ou_nome} – {grupo.evidencia}
...

A lista não é fechada. Outros colegas com experiência em {areas_relacionadas} são bem-vindos.

[SE direcionamento_pratico não vazio:]
{direcionamento_pratico}

Prazos:
[SE fluxo_continuo:]
• Fluxo contínuo (submissão aberta sem data fixa de encerramento)
[SENÃO SE prazos não vazio:]
• {prazo.data_hora} – {prazo.evento}
...
[SENÃO:]
• Prazo não informado no edital

Quem tiver interesse em participar pode responder a este e-mail até [data] com uma breve descrição de como pode contribuir. Faremos uma reunião de articulação em [data/local/link].

Página da chamada: {edital.link}
Horizon: {horizon_url}
[SE email_duvidas não vazio:]
Dúvidas à {orgao_fomento}: {email_duvidas}

[SE assinatura configurada com ao menos 1 campo:]
Atenciosamente,

{assinatura.nome}
{assinatura.setor}
{assinatura.email}
```

## 2. Regras de Renderização e Rigor Factual

1. **Omissão limpa**: seções opcionais vazias (`linhas`, `direcionamento_pratico`, `email_duvidas`, campos vazios de `assinatura`) são omitidas sem deixar linhas em branco duplicadas, rótulos órfãos ou placeholders quebrados.
2. **Evidência factual de docentes (FR-006, FR-014)**:
   - Se `projetos_relevantes` não vazio: lista até 2 projetos reais com papel e período exatos do Horizon (ex.: `coordena "Título do Projeto" (2025–2028)`).
   - Se sem projeto aderente: usa `temas_em_comum` / áreas de atuação ou produção/grupo efetivamente registrado no Horizon (ex.: `atua em Inteligência Artificial, Processamento de Imagens`), sem atribuir coordenação inexistente.
   - Se `ind.aviso` presente (ex.: docente sem Lattes): acrescenta `({ind.aviso})` de forma discreta.
3. **Validação anti-alucinação de `email_duvidas`**: `email_duvidas` só é exibido se o endereço constar literalmente no texto de origem do edital (descrição ou documento principal extraído).
4. **Divisão multiparte limpa (FR-015)**:
   - Se o texto da unidade editorial exceder `3900 - len("\n(Parte 99/99)")`, divide apenas em quebras de parágrafo (`\n\n`) ou, se um parágrafo/lista isolado exceder o orçamento, em quebras de linha (`\n`) entre itens de lista — nunca no meio de uma frase, item ou URL.
   - Quando `len(parts) > 1`, anexa `\n(Parte {i}/{N})` ao final de cada parte.
5. **Cabeçalho semanal e lembretes**:
   - Início da execução: mensagem curta com data, campus e total de editais novos (ou `"Sem editais novos nesta semana."`).
   - Fim da execução (se houver lembretes): bloco compacto `⏰ Fecham nos próximos {N} dias (já recomendados)` idêntico ao formato atual.

## 3. Interface de Composição (`IEditorialComposer`)

```python
class IEditorialComposer(Protocol):
    def compose(
        self,
        rec: Recomendacao,
        campus: str,
        today: date,
        document_text: str = "",
    ) -> EditorialBrief: ...
```

- `LLMEditorialComposer`: chama Gemini (padrão) / Mistral (conforme `LLM_PROVIDER`) com schema JSON estrito para preencher `EditorialBrief` a partir do edital + `document_text`, valida campos factuais e, em qualquer exceção/cota/timeout, delega automaticamente para `DeterministicEditorialComposer`.
- `DeterministicEditorialComposer`: constrói `EditorialBrief` 100% offline a partir dos campos estruturados de `rec.edital` (`nome`, `orgão_fomento`, `descrição`, `cronograma`, `modalidade`, `tags`, `elegibilidade`) e regex de e-mail na descrição/documento.
