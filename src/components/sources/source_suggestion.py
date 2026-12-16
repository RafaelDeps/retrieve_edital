"""
Formulário "Indicar fonte de editais" do portal (spec 018).

O portal (RafaelDeps/portal_edital PR #26) abre issues `[Fonte] …` com o rótulo
`indicacao-fonte`. Aqui só a leitura: reconhecer a issue e extrair os campos.
"Observações" é texto livre e pode ter dado pessoal: é lida e descartada.
"""

import re
from typing import Dict, List

from src.components.sources.comunidade_source import parse_sections

FONTE_LABEL = "indicacao-fonte"
FONTE_TITLE_PREFIX = "[Fonte]"

# Rótulos do template `indicar-fonte.yml`, em minúsculas e sem "(opcional)".
# Mudar um rótulo no portal exige mudar aqui.
FONTE_HEADINGS = {
    "página de editais da instituição": "pagina_editais",
    "instituição": "instituicao",
    "exemplo de edital dessa página": "exemplo_edital",
    "tipo de oferta": "tipo_oferta",
    "observações": "observacoes",
}
CHECKED_BOX = re.compile(r"^\s*[-*]\s*\[[xX]\]\s*(.+?)\s*$")


def is_fonte(issue: dict) -> bool:
    labels = {(label.get("name") or "") for label in issue.get("labels") or []}
    title = (issue.get("title") or "").strip()
    return FONTE_LABEL in labels or title.startswith(FONTE_TITLE_PREFIX)


def checked_options(text: str) -> List[str]:
    return [match.group(1) for match in map(CHECKED_BOX.match, (text or "").splitlines()) if match]


def parse_fonte(body: str) -> Dict[str, object]:
    """{"pagina_editais", "instituicao", "exemplo_edital", "tipo_oferta": [..]}."""
    fields = parse_sections(body, FONTE_HEADINGS)
    return {
        "pagina_editais": fields["pagina_editais"].strip(),
        "instituicao": " ".join(fields["instituicao"].split()),
        "exemplo_edital": fields["exemplo_edital"].strip(),
        "tipo_oferta": checked_options(fields["tipo_oferta"]),
    }
