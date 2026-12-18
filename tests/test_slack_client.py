"""Cliente do Incoming Webhook do Slack (spec 020): regra da main, falhas e URL nunca exposta."""

import io
import json
import socket
import urllib.error

import pytest

from src.recommendation import slack_client as sc

URL = "https://hooks.slack.com/services/T000/B000/SEGREDO123"


class Opener:
    def __init__(self, status=200, error=None):
        self.status, self.error, self.requests = status, error, []

    def __call__(self, request, timeout):
        self.requests.append((request, timeout))
        if self.error:
            raise self.error
        response = io.BytesIO(b"ok")
        response.status = self.status
        return response


def test_posts_json_text_with_timeout():
    opener = Opener()
    sc.SlackClient(URL, "main", opener).send("*Assunto:* oi")
    request, timeout = opener.requests[0]
    assert request.full_url == URL and request.get_method() == "POST" and timeout == 15
    assert request.get_header("Content-type") == "application/json"
    assert json.loads(request.data) == {"text": "*Assunto:* oi"}


@pytest.mark.parametrize(
    "url, branch, reason",
    [
        ("", "main", sc.WARN_NOT_CONFIGURED),
        (URL, "020-recomendacao-slack", "::notice::Slack pulado: a branch 020-recomendacao-slack não é a main."),
        (URL, "", "::notice::Slack pulado: a branch local não é a main."),
        (URL, "main", ""),
    ],
)
def test_only_main_with_the_secret_can_send(url, branch, reason):
    client = sc.SlackClient(url, branch, Opener())
    assert client.skip_reason == reason
    assert client.can_send is (reason == "")


def test_reads_secret_and_branch_from_the_environment(monkeypatch):
    monkeypatch.setenv(sc.WEBHOOK_ENV, URL)
    monkeypatch.setenv(sc.BRANCH_ENV, "main")
    assert sc.SlackClient().can_send
    monkeypatch.delenv(sc.BRANCH_ENV)
    assert not sc.SlackClient().can_send


@pytest.mark.parametrize(
    "opener, error, warning",
    [
        (Opener(error=urllib.error.HTTPError(URL, 404, "no_service", {}, io.BytesIO(b""))), sc.SlackRefused,
         "::warning::Slack recusou a mensagem (HTTP 404); envio interrompido."),
        (Opener(status=500), sc.SlackRefused, "::warning::Slack recusou a mensagem (HTTP 500); envio interrompido."),
        (Opener(error=urllib.error.URLError(f"falhou {URL}")), sc.SlackNoAnswer, sc.WARN_NO_ANSWER),
        (Opener(error=socket.timeout("timed out")), sc.SlackNoAnswer, sc.WARN_NO_ANSWER),
    ],
)
def test_failures_never_show_the_url(opener, error, warning):
    client = sc.SlackClient(URL, "main", opener)
    with pytest.raises(error) as raised:
        client.send("oi")
    assert raised.value.warning == warning
    for text in (str(raised.value), repr(raised.value), raised.value.warning, repr(client)):
        assert "SEGREDO123" not in text
    # A exceção original do urllib (que traz a URL) não fica encadeada.
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None or raised.value.__suppress_context__
