"""
Pull requests da geração de scrapers (spec 022, research.md R3 e geracao_ci.md).

- `PullRequestsClient`: lista e cria PRs pela API do GitHub; as contagens do teto de PRs abertos e do limite
  semanal vêm daqui (ramos `fonte-indicada/*`), porque o mantenedor fecha PRs na interface do GitHub.
- `prepare_branch`: cria o ramo, copia **só** os arquivos do scraper e faz o commit, sem tocar no que mais
  estiver sujo na árvore principal, e envia ao remoto; o token vai por variável de ambiente do `git`, nunca
  em argumento nem em arquivo.

Nenhum token aparece em log: os erros mostram só o código HTTP.
"""

import base64
import logging
import os
import shutil
import subprocess
import tempfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Dict, List, Optional

import requests

from src.indicadas import generator

logger = logging.getLogger(__name__)

BRANCH_PREFIX = "fonte-indicada/"
GITHUB_API = "https://api.github.com"
REPO_ENV = "GITHUB_REPOSITORY"
TIMEOUT_SEC = 30
PAGE_SIZE = 100
MAX_PAGES = 5
WEEK_DAYS = 7
COMMIT_USER = ("GitHub Action", "action@github.com")
TEMPLATES = Path(__file__).resolve().parent / "templates"


class PullRequestsError(Exception):
    """A API não respondeu como esperado: sem a contagem não dá para garantir o teto."""


def files_of(root: str, key: str) -> List[str]:
    """Os arquivos do scraper presentes na pasta, relativos à raiz (o que o PR leva)."""
    wanted = [
        generator.SCRAPER_PATH.format(key=key),
        f"{generator.FIXTURE_DIR.format(key=key)}/pagina.html",
        f"{generator.FIXTURE_DIR.format(key=key)}/links_esperados.json",
        generator.TEST_PATH.format(key=key),
        generator.FEATURE_PATH.format(key=key),
        generator.REPORT_PATH.format(key=key),
    ]
    return [relative for relative in wanted if os.path.isfile(os.path.join(root, relative))]


class PullRequestsClient:
    def __init__(self, repo: Optional[str] = None, token: str = "", session: Optional[requests.Session] = None):
        self.repo = repo or os.getenv(REPO_ENV) or ""
        self._token = (token or "").strip()
        self.session = session or requests.Session()

    def _headers(self) -> Dict[str, str]:
        headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    def _generation_prs(self) -> List[dict]:
        found: List[dict] = []
        for page in range(1, MAX_PAGES + 1):
            response = self.session.get(
                f"{GITHUB_API}/repos/{self.repo}/pulls",
                params={"state": "all", "per_page": PAGE_SIZE, "page": page, "sort": "created", "direction": "desc"},
                headers=self._headers(),
                timeout=TIMEOUT_SEC,
            )
            if response.status_code != 200:
                raise PullRequestsError(f"listar os PRs: HTTP {response.status_code}")
            batch = response.json()
            found += [pr for pr in batch if (pr.get("head") or {}).get("ref", "").startswith(BRANCH_PREFIX)]
            if len(batch) < PAGE_SIZE:
                break
        return found

    def open_count(self) -> int:
        return sum(1 for pr in self._generation_prs() if pr.get("state") == "open")

    def week_count(self, today: date) -> int:
        """PRs de geração criados nos últimos 7 dias, incluindo hoje (abertos, fechados ou mesclados)."""
        start = datetime(today.year, today.month, today.day, tzinfo=timezone.utc) - timedelta(days=WEEK_DAYS - 1)
        count = 0
        for pr in self._generation_prs():
            created = datetime.strptime(pr["created_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if created >= start:
                count += 1
        return count

    def state(self, number: int):
        """(`open` ou `closed`, mesclado?) do PR."""
        response = self.session.get(
            f"{GITHUB_API}/repos/{self.repo}/pulls/{number}", params=None, headers=self._headers(), timeout=TIMEOUT_SEC,
        )
        if response.status_code != 200:
            raise PullRequestsError(f"ler o PR #{number}: HTTP {response.status_code}")
        body = response.json()
        return body.get("state"), bool(body.get("merged") or body.get("merged_at"))

    def create(self, head: str, base: str, title: str, body: str) -> int:
        response = self.session.post(
            f"{GITHUB_API}/repos/{self.repo}/pulls",
            json={"title": title, "head": head, "base": base, "body": body},
            headers=self._headers(),
            timeout=TIMEOUT_SEC,
        )
        if response.status_code != 201:
            raise PullRequestsError(f"abrir o PR: HTTP {response.status_code}")
        return int(response.json().get("number") or 0)


def pr_body(nome: str, key: str, pagina: str, origem: str, relatorio: str) -> str:
    template = (TEMPLATES / "pr_body.md.tmpl").read_text(encoding="utf-8")
    return (
        template.replace("$TITULO", f"Fonte indicada: {nome} ({key})")
        .replace("$ORIGEM", origem)
        .replace("$PAGINA", pagina)
        .replace("$RELATORIO", relatorio.rstrip())
        .replace("$KEY", key)
    )


def _git(cwd: str, *args: str, env: Optional[Dict[str, str]] = None) -> str:
    done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, env=env)
    if done.returncode != 0:
        raise PullRequestsError(f"git {args[0]} falhou: {done.stderr.strip().splitlines()[-1:] or done.returncode}")
    return done.stdout


def _push_env(token: str) -> Dict[str, str]:
    env = dict(os.environ)
    if token:
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        env.update({
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"AUTHORIZATION: basic {basic}",
        })
    return env


def prepare_branch(
    repo_root: str, staging_root: str, key: str, nome: str, version: int = 1, token: str = "", base: str = "",
) -> str:
    """
    Cria o ramo do PR em uma árvore de trabalho separada (`git worktree`), commita só os arquivos do scraper
    e envia ao remoto. O ramo parte de `origin/<base>` quando `base` é dado (ramo de destino dos PRs), senão do `HEAD` da árvore principal, que não muda. Devolve o nome do ramo.
    """
    branch = f"{BRANCH_PREFIX}{key}" + (f"-v{version}" if version > 1 else "")
    files = files_of(staging_root, key)
    if not files:
        raise PullRequestsError(f"sem arquivos do scraper {key} na pasta de trabalho")
    worktree = tempfile.mkdtemp(prefix="fonte_indicada_")
    try:
        _git(repo_root, "worktree", "add", "-q", "-b", branch, worktree, f"origin/{base}" if base else "HEAD")
        for relative in files:
            target = os.path.join(worktree, relative)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copyfile(os.path.join(staging_root, relative), target)
        _git(worktree, "add", "--", *files)
        staged = set(_git(worktree, "diff", "--cached", "--name-only").split())
        if staged != set(files):
            raise PullRequestsError(f"arquivos inesperados no commit: {sorted(staged ^ set(files))}")
        prefix = "fix: correção da fonte indicada" if version > 1 else "feat: fonte indicada"
        _git(worktree, "-c", f"user.name={COMMIT_USER[0]}", "-c", f"user.email={COMMIT_USER[1]}",
             "commit", "-q", "-m", f"{prefix} {nome} ({key})\n\nGerado pelo coletor; revisar antes do merge.")
        _git(worktree, "push", "-q", "origin", f"{branch}:{branch}", env=_push_env(token))
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", worktree], cwd=repo_root, capture_output=True)
        shutil.rmtree(worktree, ignore_errors=True)
    return branch
