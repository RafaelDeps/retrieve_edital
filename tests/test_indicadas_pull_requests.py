"""PRs da geração (spec 022, FR-002/FR-004/FR-018/FR-019): ramo, commit só dos arquivos, contagens pela API."""

import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from src.indicadas import generator, pull_requests as prs
from tests.fakes.fake_scraper_ai import FakeScraperAI

FIXTURES = Path(__file__).parent / "fixtures" / "indicadas"
EXEMPLO = (FIXTURES / "exemplo" / "exemplo_instituto.py").read_text(encoding="utf-8")
HTML = (FIXTURES / "paginas" / "lista_paginada.html").read_text(encoding="utf-8")
TODAY = date(2026, 12, 17)


class Resposta:
    def __init__(self, status, corpo):
        self.status_code, self._corpo = status, corpo

    def json(self):
        return self._corpo


class FakeSession:
    def __init__(self, pulls=None, status=200):
        self.pulls = pulls or []
        self.status = status
        self.posts = []
        self.gets = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.gets.append((url, params, headers))
        page = (params or {}).get("page", 1)
        return Resposta(self.status, self.pulls if page == 1 else [])

    def post(self, url, json=None, headers=None, timeout=None):
        self.posts.append((url, json, headers))
        return Resposta(201, {"number": 77, "html_url": "https://github.com/x/y/pull/77"})


def _pull(ref, state, created, merged=None):
    return {"number": 1, "state": state, "created_at": created, "merged_at": merged, "head": {"ref": ref}}


# ---- contagens pela API ---------------------------------------------------------------------------


def test_counts_open_prs_and_prs_of_the_week_by_branch_prefix():
    pulls = [
        _pull("fonte-indicada/a", "open", "2026-12-16T10:00:00Z"),
        _pull("fonte-indicada/b", "closed", "2026-12-14T10:00:00Z", merged="2026-12-15T10:00:00Z"),
        _pull("fonte-indicada/c", "closed", "2026-12-01T10:00:00Z"),
        _pull("feature/outra", "open", "2026-12-16T10:00:00Z"),
        _pull("fonte-indicada/d-v2", "open", "2026-12-10T10:00:00Z"),
    ]
    client = prs.PullRequestsClient("o/r", "token", FakeSession(pulls))
    assert client.open_count() == 2
    assert client.week_count(TODAY) == 2  # a e b; a c e a d são mais antigas que 7 dias


def test_week_window_is_seven_days_inclusive_of_today():
    pulls = [_pull("fonte-indicada/a", "open", "2026-12-11T00:00:00Z"), _pull("fonte-indicada/b", "open", "2026-12-10T23:59:59Z")]
    client = prs.PullRequestsClient("o/r", "token", FakeSession(pulls))
    assert client.week_count(TODAY) == 1


def test_a_failed_listing_raises_so_the_caller_does_not_generate_blindly():
    client = prs.PullRequestsClient("o/r", "token", FakeSession(status=403))
    with pytest.raises(prs.PullRequestsError):
        client.open_count()


def test_create_posts_head_base_title_and_body_without_leaking_the_token():
    session = FakeSession()
    client = prs.PullRequestsClient("dono/repo", "segredo", session)
    number = client.create("fonte-indicada/x", "main", "Fonte indicada: X", "corpo")
    url, payload, headers = session.posts[0]
    assert number == 77 and url.endswith("/repos/dono/repo/pulls")
    assert payload == {"title": "Fonte indicada: X", "head": "fonte-indicada/x", "base": "main", "body": "corpo"}
    assert headers["Authorization"] == "Bearer segredo"


# ---- ramo e commit (git de verdade, remoto local) -----------------------------------------------------


def _git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path):
    remote = tmp_path / "remote.git"
    _git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    work = tmp_path / "work"
    _git(tmp_path, "clone", str(remote), str(work))
    _git(work, "config", "user.email", "t@example.org")
    _git(work, "config", "user.name", "Teste")
    (work / "registry").mkdir()
    (work / "registry" / "fontes_indicadas.json").write_text("{}\n", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-m", "inicio")
    _git(work, "push", "origin", "HEAD:main")
    return work, remote


def _staged(tmp_path):
    staging = tmp_path / "staging"
    result = generator.attempt(FakeScraperAI(["```python\n" + EXEMPLO + "\n```"]),
                               generator.GenerationRequest("i10", "UFMG", "https://www.ufmg.br/prpq/editais/"),
                               HTML, str(staging), example_code=EXEMPLO)
    assert result.ok, result.falha
    (staging / "docs" / "indicadas").mkdir(parents=True, exist_ok=True)
    (staging / "docs/indicadas/exemplo_instituto.md").write_text("### Leitura real\n", encoding="utf-8")
    return staging


def test_branch_has_only_the_files_of_the_scraper_and_pushes_to_the_remote(tmp_path, repo):
    work, remote = repo
    staging = _staged(tmp_path)
    (work / "registry" / "fontes_indicadas.json").write_text('{"alterado": true}\n', encoding="utf-8")  # fora do PR
    (work / "intruso.txt").write_text("não vai", encoding="utf-8")
    branch = prs.prepare_branch(str(work), str(staging), "exemplo_instituto", "Exemplo")
    assert branch == "fonte-indicada/exemplo_instituto"
    committed = _git(work, "show", "--name-only", "--format=", branch).split()
    assert sorted(committed) == sorted(prs.files_of(str(staging), "exemplo_instituto"))
    assert "intruso.txt" not in committed and "registry/fontes_indicadas.json" not in committed
    assert _git(work, "branch", "--show-current").strip() == "main"
    assert branch in _git(remote, "branch", "--list").replace("*", "")
    message = _git(work, "log", "-1", "--format=%s", branch).strip()
    assert message.startswith("feat: fonte indicada") and "Exemplo" in message
    # o que estava sujo na árvore principal continua do jeito que estava
    assert (work / "intruso.txt").exists()
    assert (work / "registry" / "fontes_indicadas.json").read_text(encoding="utf-8") == '{"alterado": true}\n'


def test_correction_uses_the_versioned_branch_and_commit_message(tmp_path, repo):
    work, _ = repo
    staging = _staged(tmp_path)
    branch = prs.prepare_branch(str(work), str(staging), "exemplo_instituto", "Exemplo", version=2)
    assert branch == "fonte-indicada/exemplo_instituto-v2"
    assert _git(work, "log", "-1", "--format=%s", branch).strip().startswith("fix: correção da fonte indicada")


def test_the_six_support_files_are_listed(tmp_path):
    staging = _staged(tmp_path)
    files = prs.files_of(str(staging), "exemplo_instituto")
    assert sorted(files) == sorted([
        "src/components/sources/indicadas/exemplo_instituto.py",
        "tests/fixtures/indicadas/exemplo_instituto/pagina.html",
        "tests/fixtures/indicadas/exemplo_instituto/links_esperados.json",
        "tests/indicadas/test_exemplo_instituto.py",
        "docs/features/indicadas/exemplo_instituto.feature",
        "docs/indicadas/exemplo_instituto.md",
    ])


def test_pr_body_comes_from_the_template():
    body = prs.pr_body("Exemplo", "exemplo_instituto", "https://www.ufmg.br/prpq/editais/",
                       "Gerado a partir de RafaelDeps/portal_edital#10.", "### Leitura real\n- Links: 3\n")
    assert "## Fonte indicada: Exemplo (exemplo_instituto)" in body
    assert "RafaelDeps/portal_edital#10" in body and "### Leitura real" in body
    assert body.rstrip().endswith("https://claude.com/claude-code)")


def test_the_branch_starts_from_the_target_branch_when_a_base_is_given(tmp_path, repo):
    work, _ = repo
    _git(work, "switch", "-q", "-c", "fontes-indicadas")
    (work / "marca.txt").write_text("só na base", encoding="utf-8")
    _git(work, "add", "-A")
    _git(work, "commit", "-q", "-m", "base")
    _git(work, "push", "-q", "origin", "fontes-indicadas")
    _git(work, "switch", "-q", "main")
    staging = _staged(tmp_path)
    branch = prs.prepare_branch(str(work), str(staging), "exemplo_instituto", "Exemplo", base="fontes-indicadas")
    assert _git(work, "show", f"{branch}:marca.txt") == "só na base"
