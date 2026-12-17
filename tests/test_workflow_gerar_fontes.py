"""O job `gerar-fontes` do workflow diário (spec 022, contracts/geracao_ci.md): cada segredo só onde é usado."""

import re
from pathlib import Path

WORKFLOW = (Path(__file__).resolve().parents[1] / ".github" / "workflows" / "run_scraper.yml").read_text(encoding="utf-8")


def _job(name):
    match = re.search(rf"^  {name}:\n(.*?)(?=^  [\w-]+:\n|\Z)", WORKFLOW, re.MULTILINE | re.DOTALL)
    assert match, f"job {name} não encontrado"
    return match.group(0)


def _steps(job):
    parts = re.split(r"^    - name: ", job, flags=re.MULTILINE)[1:]
    return {part.splitlines()[0].strip(): part for part in parts}


def _secrets(text):
    return set(re.findall(r"secrets\.([A-Z_]+)", text))


def test_the_job_runs_after_the_daily_scrape_and_even_if_it_failed():
    job = _job("gerar-fontes")
    assert "needs: scrape-editais" in job and "if: ${{ !cancelled() }}" in job


def test_checkout_does_not_persist_credentials():
    job = _job("gerar-fontes")
    assert "persist-credentials: false" in _steps(job)["Checkout Repository"]


def test_each_secret_appears_only_in_the_step_that_uses_it():
    steps = _steps(_job("gerar-fontes"))
    by_step = {name: _secrets(text) for name, text in steps.items()}
    assert by_step["Gerar scrapers das indicações"] == {"GEMINI_API_KEY", "MISTRAL_API_KEY"}
    assert by_step["Abrir os PRs"] == {"GERACAO_PR_TOKEN"}
    assert by_step["Responder as indicações"] == {"PORTAL_ISSUES_TOKEN"}
    others = {name: found for name, found in by_step.items()
              if name not in ("Gerar scrapers das indicações", "Abrir os PRs", "Responder as indicações")}
    assert all(not found for found in others.values())


def test_the_generation_step_has_no_write_credentials():
    step = _steps(_job("gerar-fontes"))["Gerar scrapers das indicações"]
    assert "GERACAO_PR_TOKEN" not in step and "PORTAL_ISSUES_TOKEN" not in step


def test_the_job_runs_the_three_scripts_in_order():
    job = _job("gerar-fontes")
    order = [job.index(script) for script in ("gerar_fontes.py", "abrir_prs_fontes.py", "responder_indicacoes.py")]
    assert order == sorted(order)


def test_the_daily_job_does_not_have_the_pr_token():
    assert "GERACAO_PR_TOKEN" not in _job("scrape-editais")
