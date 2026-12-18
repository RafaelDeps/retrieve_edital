"""
Recomendação semanal no Slack (spec 020).

Horizon, embeddings, IA e Slack falsos; nada abre rede. Os vetores falsos contam
temas (gênero, IA, energia, café, química) com uma base pequena comum, para a
semelhança ser previsível. O Horizon vem de `horizon_slack.json`, um recorte com
os campos reais do arquivo do Horizon: pessoas da Serra com e sem Lattes, de outro
campus, sem campus, e um grupo de pesquisa de café ligado a uma química.
"""

import io
import json
import re
import shutil
import unicodedata
import urllib.error
from datetime import date
from pathlib import Path

import pytest
from pytest_bdd import given, parsers, scenarios, then, when

from src.components.transforms.extraction_service import AIUnavailableError
from src.flows import recommend_flow
from src.recommendation import horizon_profiles as hp
from src.recommendation.editorial import DeterministicEditorialComposer, LLMEditorialComposer
from src.recommendation.embeddings import CACHE_FILENAME, EmbeddingCache, IEmbeddingService
from src.recommendation.message import MESSAGE_LIMIT_ENV
from src.recommendation.sent_store import FILENAME as SENT_FILENAME
from src.recommendation.slack_client import SlackClient, SlackRefused

scenarios("../../docs/features/recomendacao_slack.feature")

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "recomendacao"
FAKE_WEBHOOK = "https://hooks.slack.com/services/T000/B000/SEGREDOWEBHOOK"
TOPICS = (
    ("genero", "violencia", "sociolog", "mulheres"),
    ("inteligencia", "artificial", "learning", "cyber", "neura", "intrusion"),
    ("energia", "solar", "eletric", "renovav"),
    ("cafe", "agro", "agricult", "cultivo", "coffee"),
    ("quimic", "materia", "catalis"),
)
GENDER_DOCUMENT = "Chamada CNPq 38/2026. O valor global da chamada é de R$ 500.000,00."


def _plain(text):
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


class TopicEmbedder(IEmbeddingService):
    def __init__(self, fail_after_calls=None):
        self.calls = 0
        self.fail_after_calls = fail_after_calls

    def embed(self, texts):
        if self.fail_after_calls is not None and self.calls >= self.fail_after_calls:
            raise AIUnavailableError("cota diária esgotada")
        self.calls += 1
        return [[0.05] + [float(sum(_plain(t).count(k) for k in topic)) for topic in TOPICS] for t in texts]


class FakeSlack:
    def __init__(self, refuse_at=None):
        self.refuse_at, self.sent, self.skip_reason = refuse_at, [], ""

    def send(self, text):
        if self.refuse_at is not None and len(self.sent) + 1 == self.refuse_at:
            raise SlackRefused(500)
        self.sent.append(text)


class FakeAI:
    """Explica cada edital e escreve um porquê que cita a primeira evidência de cada pessoa."""

    def __init__(self, generic_for=()):
        self.generic_for = set(generic_for)

    def __call__(self, system_prompt, prompt):
        payload = json.loads(prompt.split("Dados de entrada:\n", 1)[1])
        porques = []
        for pessoa in payload["pessoas"]:
            if pessoa["nome"] in self.generic_for:
                frase = "Tem ampla experiência na área e pode contribuir muito."
            else:
                evidencia = pessoa["evidencias"][0]
                citado = evidencia.split('"')[1]
                frase = f'Trabalha com "{citado}", que é o tema central desta chamada.'
            porques.append({"id": pessoa["id"], "frase": frase})
        nome = payload["edital"]["nome"]
        valor = "R$ 500.000,00" if "GÊNERO" in nome else ""
        return json.dumps({
            "explicacao": f"Este edital financia projetos sobre {nome.lower()}. Serve para pesquisadores doutores.",
            "valor": valor,
            "email_duvidas": "",
            "porques": porques,
        }, ensure_ascii=False)


class FakeOpener:
    """Responde 200 e, na mensagem `fail_at`, um HTTP 500 com a URL na exceção (como o urllib faz)."""

    def __init__(self, fail_at):
        self.fail_at, self.calls = fail_at, 0

    def __call__(self, request, timeout):
        self.calls += 1
        if self.calls == self.fail_at:
            raise urllib.error.HTTPError(request.full_url, 500, "Internal Error", {}, io.BytesIO(b""))
        response = io.BytesIO(b"ok")
        response.status = 200
        return response


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    for name in ("GITHUB_STEP_SUMMARY", "RECOMENDACAO_CAMPUS", MESSAGE_LIMIT_ENV, "RECOMENDACAO_MAX_PROFESSORES",
                 "RECOMENDACAO_DESVIOS"):
        monkeypatch.delenv(name, raising=False)
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    output = tmp_path / "output"
    shutil.copytree(FIXTURES / "editais", output)
    horizon = json.loads((FIXTURES / "horizon_slack.json").read_text(encoding="utf-8"))
    return {
        "output": output, "registry": tmp_path / "registry", "summary": summary, "horizon": horizon,
        "slack": FakeSlack(), "embedder": TopicEmbedder(), "runs": [], "campus": "Serra",
        "composer": DeterministicEditorialComposer(), "loader": None, "monkeypatch": monkeypatch,
    }


def _loader(ctx):
    researchers = ctx["horizon"]["researchers"]
    campus = ctx["campus"]
    return (
        hp.professors_from_records(researchers, campus, ctx["horizon"]["initiatives"]),
        hp.without_lattes(researchers, campus),
        hp.ORIGIN_HORIZON,
    )


def _edital(path, slug, nome, desc, fim, fonte):
    data = json.loads((FIXTURES / "editais" / "fapes_ia.json").read_text(encoding="utf-8"))
    data.update(nome=nome, descrição=desc, data_encerramento=fim, fonte_key=fonte,
                link=f"https://exemplo/{slug}", elegibilidade=None, tags=[])
    (path / f"{slug}.json").write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


# ---- Given -----------------------------------------------------------------------------------


@given("the people of the Horizon fixture")
def people(ctx):
    ctx["loader"] = lambda: _loader(ctx)


@given("the editais of the fixture")
def editais(ctx):
    assert len(list(ctx["output"].glob("*.json"))) == 8


@given(parsers.parse('the campus is "{campus}"'))
def campus_is(ctx, campus):
    ctx["campus"] = campus
    ctx["monkeypatch"].setenv("RECOMENDACAO_CAMPUS", campus)


@given(parsers.parse("{n:d} more people of the campus working on artificial intelligence"))
def more_people(ctx, n):
    for i in range(n):
        ctx["horizon"]["researchers"].append({
            "name": f"Pessoa IA {i:02d}", "campus": {"id": 10, "name": "Serra"},
            "resume": "Pesquisa em inteligência artificial aplicada.",
            "academic_education": [{"degree": "Doutorado", "course_name": "Informática", "end_year": 2015}],
            "articles": [{"title": f"Inteligência artificial aplicada ao caso {i}", "year": 2025}],
            "initiatives": [{"name": f"Inteligência artificial aplicada em projeto {i}"}],
            "research_groups": [], "knowledge_areas": [{"name": "Inteligência artificial"}], "advisorships": [],
        })


@given("a loose recommendation threshold")
def loose_threshold(ctx):
    # Com muitas pessoas parecidas, ninguém se destaca 1,5 desvio acima: afrouxa o limite.
    ctx["monkeypatch"].setenv("RECOMENDACAO_DESVIOS", "0.01")


@given(parsers.parse('the edital "{slug}" requires "{degree}"'))
def requires(ctx, slug, degree):
    path = ctx["output"] / f"{slug}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["elegibilidade"] = {"titulacao_minima": degree, "areas_conhecimento": [], "requisitos_resumo": ""}
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


@given(parsers.parse("{n:d} extra Brazilian editais and {m:d} extra Horizon calls about artificial intelligence"))
def many(ctx, n, m):
    for i in range(n):
        _edital(ctx["output"], f"br{i}", f"EDITAL EXTRA {i} DE INTELIGÊNCIA ARTIFICIAL",
                "Projetos de inteligência artificial e aprendizado de máquina " * 5, "2027-01-15", "cnpq")
    for i in range(m):
        _edital(ctx["output"], f"hz{i}", f"HORIZON AI CALL {i}", "Artificial intelligence and machine learning",
                "2027-02-15", "horizon")


@given(parsers.parse("the message limit is {limit:d} characters"))
def message_limit(ctx, limit):
    ctx["monkeypatch"].setenv(MESSAGE_LIMIT_ENV, str(limit))


@given("the AI explains the editais and gives the reasons")
def ai_ok(ctx):
    ctx["ai"] = FakeAI()
    ctx["composer"] = LLMEditorialComposer(api_key="teste", llm_call=ctx["ai"])


@given(parsers.parse('the AI writes a generic reason for "{name}"'))
def ai_generic(ctx, name):
    ctx["ai"].generic_for.add(name)


@given("the AI is unavailable")
def ai_down(ctx):
    def boom(system_prompt, prompt):
        raise RuntimeError("cota esgotada")

    ctx["composer"] = LLMEditorialComposer(api_key="teste", llm_call=boom)


@given("Slack refuses the third message")
def slack_refuses(ctx):
    ctx["slack"] = FakeSlack(refuse_at=3)


@given("the real Slack client on main whose webhook answers 500 to the second message")
def real_client(ctx):
    ctx["slack"] = SlackClient(webhook_url=FAKE_WEBHOOK, branch="main", opener=FakeOpener(fail_at=2))


@given("the Horizon export is unavailable and there is no previous copy")
def horizon_down(ctx):
    ctx["loader"] = lambda: ([], [], hp.ORIGIN_NONE)


@given("the AI quota runs out after the people")
def quota(ctx):
    ctx["embedder"] = TopicEmbedder(fail_after_calls=0)
    ctx["embedder_split"] = True


# ---- When ------------------------------------------------------------------------------------


def _run(ctx, today, slack):
    if ctx.get("embedder_split"):
        # Os vetores das pessoas já estão no cache (semana anterior); a cota acaba nos editais.
        cache = EmbeddingCache(str(ctx["registry"] / CACHE_FILENAME))
        cache.vectors_for([p.texto for p in ctx["loader"]()[0]], TopicEmbedder(), date.fromisoformat(today))
        cache.save()
    before = len(getattr(slack, "sent", []))
    code = recommend_flow.run(
        today=date.fromisoformat(today), profiles_loader=ctx["loader"], embedder=ctx["embedder"],
        slack=slack, output_dir=str(ctx["output"]), registry_dir=str(ctx["registry"]),
        composer=ctx["composer"],
        document_fetcher=lambda edital: GENDER_DOCUMENT if "GÊNERO" in (edital.get("nome") or "") else "",
    )
    sent = list(getattr(slack, "sent", []))[before:]
    ctx["runs"].append({"code": code, "sent": sent})


@when(parsers.parse("the weekly recommendation runs on {today}"))
def run_default(ctx, today, capsys, caplog):
    caplog.set_level("INFO")
    _run(ctx, today, ctx["slack"])
    ctx["output_text"] = ctx.get("output_text", "") + capsys.readouterr().out
    ctx["log_text"] = caplog.text


@when(parsers.parse("the weekly recommendation runs on {today} without the webhook secret"))
def run_no_secret(ctx, today, capsys):
    _run(ctx, today, SlackClient(webhook_url="", branch="main"))
    ctx["output_text"] = capsys.readouterr().out


@when(parsers.parse('the weekly recommendation runs on {today} on the branch "{branch}"'))
def run_branch(ctx, today, branch, capsys):
    _run(ctx, today, SlackClient(webhook_url=FAKE_WEBHOOK, branch=branch, opener=FakeOpener(fail_at=0)))
    ctx["output_text"] = capsys.readouterr().out


# ---- Then ------------------------------------------------------------------------------------


def _messages(ctx, index=0):
    return ctx["runs"][index]["sent"]


def _all(ctx, index=0):
    return "\n".join(_messages(ctx, index))


def _message_about(ctx, fragment, index=0):
    found = [m for m in _messages(ctx, index) if fragment in m.split("\n", 1)[0]]
    assert found, f"nenhuma mensagem sobre {fragment}"
    return found[0]


def _line_of(ctx, name):
    return next(line for line in _all(ctx).splitlines() if f"*{name}*" in line)


def _marked(ctx):
    path = ctx["registry"] / SENT_FILENAME
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def _summary(ctx):
    return ctx["summary"].read_text(encoding="utf-8") if ctx["summary"].exists() else ""


@then(parsers.parse('the message recommends "{name}" for "{fragment}"'))
def recommends(ctx, name, fragment):
    assert f"*{name}*" in _message_about(ctx, fragment)


@then(parsers.parse('the messages do not mention "{text}"'))
def not_mention(ctx, text):
    assert text not in _all(ctx)


@then(parsers.parse('the summary lists "{name}" among the people ignored without Lattes'))
def summary_ignored(ctx, name):
    line = next(line for line in _summary(ctx).splitlines() if "Ignorados sem Lattes" in line)
    assert name in line


@then(parsers.parse('the message about "{fragment}" recommends at most {n:d} people'))
def at_most(ctx, fragment, n):
    message = _message_about(ctx, fragment)
    assert 0 < message.count("\n• *") <= n


@then(parsers.parse('the message about "{fragment}" explains "{text}"'))
def explains(ctx, fragment, text):
    assert text in _message_about(ctx, fragment)


@then(parsers.parse('the message about "{fragment}" has the fixed line "{line}"'))
def has_fixed_line(ctx, fragment, line):
    assert line in _message_about(ctx, fragment).splitlines()


@then(parsers.parse('the line of "{name}" says "{text}"'))
def line_says(ctx, name, text):
    assert text in _line_of(ctx, name)


@then(parsers.parse('the line of "{name}" does not say "{text}"'))
def line_not_says(ctx, name, text):
    assert text not in _line_of(ctx, name)


@then(parsers.parse('the summary says "{text}"'))
def summary_says(ctx, text):
    assert text in _summary(ctx)


@then(parsers.parse('the message about "{fragment}" starts with "{text}"'))
def starts_with(ctx, fragment, text):
    assert _message_about(ctx, fragment).startswith(text)


@then(parsers.parse('the message about "{fragment}" says "{text}"'))
def message_says(ctx, fragment, text):
    assert text in _message_about(ctx, fragment)


@then("the Horizon messages come after the Brazilian ones")
def horizon_after(ctx):
    kinds = ["horizon" if "[Horizon Europe" in m.split("\n", 1)[0] else "br" for m in _messages(ctx)]
    assert "horizon" in kinds and "br" in kinds
    assert kinds.index("horizon") > max(i for i, k in enumerate(kinds) if k == "br")


@then(parsers.parse('every Horizon message starts with "{text}"'))
def horizon_subject(ctx, text):
    horizon = [m for m in _messages(ctx) if "Horizon Europe –" in m.split("\n", 1)[0]]
    assert horizon and all(m.startswith(text) for m in horizon)


@then(parsers.parse("every message has at most {limit:d} characters"))
def size_ok(ctx, limit):
    assert all(len(m) <= limit for m in _messages(ctx))


@then("the split messages are numbered and no person line is cut")
def split_ok(ctx):
    numbered = [m for m in _messages(ctx) if re.search(r"\(parte \d+/\d+\)$", m)]
    assert numbered
    for message in _messages(ctx):
        for line in message.splitlines():
            if line.startswith("• *"):
                assert line.count("*") >= 2 and not line.endswith("…"), line


@then(parsers.parse("at most {n:d} Horizon calls are posted"))
def horizon_max(ctx, n):
    starts = [m for m in _messages(ctx) if m.startswith("*Assunto:* [Horizon Europe")]
    assert 0 < len(starts) <= n


@then(parsers.parse("{n:d} messages are posted to Slack"))
def posted(ctx, n):
    assert len(_messages(ctx)) == n


@then(parsers.parse("{n:d} editais are marked as sent"))
def marked(ctx, n):
    assert len(_marked(ctx)) == n


@then(parsers.parse("the exit code is {code:d}"))
def exit_code(ctx, code):
    assert ctx["runs"][0]["code"] == code


@then("the second run posts only the reminder")
def only_reminder(ctx):
    sent = _messages(ctx, 1)
    assert len(sent) == 1 and sent[0].startswith("*Lembrete:*")


@then(parsers.parse('the reminder mentions "{fragment}"'))
def reminder_mentions(ctx, fragment):
    assert fragment in _messages(ctx, 1)[0]


@then("the second run posts nothing")
def second_nothing(ctx):
    assert _messages(ctx, 1) == []


@then(parsers.parse("nothing is posted and the exit code is {code:d}"))
def nothing_posted(ctx, code):
    assert _messages(ctx) == [] and ctx["runs"][0]["code"] == code


@then("no edital is marked as sent")
def none_marked(ctx):
    assert _marked(ctx) == {}


@then(parsers.parse('the output says "{text}"'))
def output_says(ctx, text):
    assert text in ctx["output_text"]


@then("the webhook URL appears nowhere")
def no_url(ctx):
    secret = "SEGREDOWEBHOOK"
    assert secret not in ctx["output_text"]
    assert secret not in ctx["log_text"]
    assert secret not in _summary(ctx)
    assert secret not in repr(ctx["slack"])
