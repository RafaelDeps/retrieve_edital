"""
Áreas do Horizon Europe em português (recomendação semanal, ajuste de 18/12/2026).

A coleta do Horizon grava a descrição com a taxonomia do programa em inglês ("Área: Horizon Europe
(HORIZON); Global Challenges and European Industrial Competitiveness; ..."). A mensagem da recomendação
é toda em português, menos o título do edital, então:

- `translate_areas` traduz as áreas por uma tabela fixa e **deixa de fora** o que não estiver nela (nunca
  mostra inglês);
- `english_terms` acha, num texto em português, as áreas do Horizon que ficaram em inglês: a resposta da
  IA com esses termos é recusada e vale a contingência.

Nomes próprios (Horizon Europe, ERC, EIC, EIT, MSCA, Innovative Health Initiative) não contam como inglês.
"""

import re
import unicodedata
from typing import Dict, List

PROGRAMME_NAME = "Horizon Europe (HORIZON)"

AREAS_PT: Dict[str, str] = {
    "Additional EIC activities": "Atividades complementares do EIC",
    "Advanced Computing and Big Data": "Computação Avançada e Big Data",
    "Advanced Materials": "Materiais Avançados",
    "Agriculture, Forestry and Rural Areas": "Agricultura, Florestas e Áreas Rurais",
    "Artificial Intelligence and Robotics": "Inteligência Artificial e Robótica",
    "Bio-based Innovation Systems in the EU Bioeconomy": "Sistemas de Inovação de Base Biológica na Bioeconomia da UE",
    "Biodiversity and Natural Resources": "Biodiversidade e Recursos Naturais",
    "Buildings and Industrial Facilities in Energy Transition": "Edifícios e Instalações Industriais na Transição Energética",
    "Circular Systems": "Sistemas Circulares",
    "Civil Security for Society": "Segurança Civil para a Sociedade",
    "Clean, Safe and Accessible Transport and Mobility": "Transporte e Mobilidade Limpos, Seguros e Acessíveis",
    "Climate Science and Solutions": "Ciência e Soluções para o Clima",
    "Climate, Energy and Mobility": "Clima, Energia e Mobilidade",
    "Consolidating and Developing the Landscape of European Research Infrastructures":
        "Consolidação e Desenvolvimento das Infraestruturas de Pesquisa Europeias",
    "Cultural Heritage": "Patrimônio Cultural",
    "Culture, creativity and inclusive society": "Cultura, Criatividade e Sociedade Inclusiva",
    "Cybersecurity": "Cibersegurança",
    "Democracy and Governance": "Democracia e Governança",
    "Digital, Industry and Space": "Digital, Indústria e Espaço",
    "Disaster-Resilient Societies": "Sociedades Resilientes a Desastres",
    "Emerging enabling technologies": "Tecnologias Habilitadoras Emergentes",
    "Energy Storage": "Armazenamento de Energia",
    "Energy Supply": "Fornecimento de Energia",
    "Energy Systems and Grids": "Sistemas e Redes de Energia",
    "Environmental Observation": "Observação Ambiental",
    "Environmental and Social Health Determinants": "Determinantes Ambientais e Sociais da Saúde",
    "European Research Council (ERC)": "Conselho Europeu de Pesquisa (ERC)",
    "European innovation ecosystems": "Ecossistemas Europeus de Inovação",
    "Excellent Science": "Ciência de Excelência",
    "Food Systems": "Sistemas Alimentares",
    "Food, Bioeconomy Natural Resources, Agriculture and Environment":
        "Alimentação, Bioeconomia, Recursos Naturais, Agricultura e Meio Ambiente",
    "Fostering new Skills through Excellent Training of Researchers":
        "Novas Competências pela Formação de Excelência de Pesquisadores",
    "Frontier science": "Ciência de Fronteira",
    "Gender equality": "Igualdade de Gênero",
    "Global Challenges and European Industrial Competitiveness": "Desafios Globais e Competitividade Industrial Europeia",
    "Health": "Saúde",
    "Health Care Systems": "Sistemas de Saúde",
    "Health throughout the Life Course": "Saúde ao Longo da Vida",
    "Improving and Facilitating Synergies": "Melhoria e Facilitação de Sinergias",
    "Industrial Competitiveness in Transport": "Competitividade Industrial nos Transportes",
    "Infectious Diseases, including poverty-related and neglected diseases":
        "Doenças Infecciosas, incluindo doenças ligadas à pobreza e negligenciadas",
    "Innovative Europe": "Europa Inovadora",
    "Innovative Health Initiative": "Iniciativa Saúde Inovadora (IHI)",
    "Key Digital Technologies": "Tecnologias Digitais Essenciais",
    "Marie Skłodowska-Curie Actions (MSCA)": "Ações Marie Skłodowska-Curie (MSCA)",
    "Next Generation Internet": "Internet da Próxima Geração",
    "Non-Communicable and Rare Diseases": "Doenças Não Transmissíveis e Raras",
    "Nurturing Excellence through Mobility of Researchers across Borders, Sectors and Disciplines":
        "Excelência pela Mobilidade de Pesquisadores entre Países, Setores e Disciplinas",
    "Open science": "Ciência Aberta",
    "Opening, Integrating and Interconnecting Research Infrastructures":
        "Abertura, Integração e Interconexão de Infraestruturas de Pesquisa",
    "Promoting Public Outreach": "Promoção da Divulgação ao Público",
    "Protection and Security": "Proteção e Segurança",
    "Reforming and enhancing the European R&I System": "Reforma e Fortalecimento do Sistema Europeu de P&I",
    "Reinforcing European Research Infrastructure policy and International Cooperation":
        "Política Europeia de Infraestruturas de Pesquisa e Cooperação Internacional",
    "Research infrastructures": "Infraestruturas de Pesquisa",
    "Seas, Oceans and Inland Waters": "Mares, Oceanos e Águas Interiores",
    "Smart Mobility": "Mobilidade Inteligente",
    "Social and Economic Transformations": "Transformações Sociais e Econômicas",
    "Space, including Earth Observation": "Espaço, incluindo Observação da Terra",
    "Strengthening Human Resources and Skills Development across the European Research Area":
        "Recursos Humanos e Desenvolvimento de Competências no Espaço Europeu de Pesquisa",
    "The Accelerator": "Accelerator do EIC (aceleração de empresas)",
    "The European Innovation Council (EIC)": "Conselho Europeu de Inovação (EIC)",
    "The European Institute of Innovation and Technology (EIT)": "Instituto Europeu de Inovação e Tecnologia (EIT)",
    "The Pathfinder for Advanced Research": "Pathfinder do EIC (pesquisa avançada)",
    "The innovation potential of European Research Infrastructures and activities for Innovation and Training":
        "Potencial de Inovação das Infraestruturas de Pesquisa Europeias e Atividades de Inovação e Formação",
    "Tools, Technologies and Digital Solutions for Health and Care, including personalised medicine":
        "Ferramentas, Tecnologias e Soluções Digitais para Saúde e Cuidado, incluindo medicina personalizada",
    "Widening Participation and Strengthening the European Research Area":
        "Ampliação da Participação e Fortalecimento do Espaço Europeu de Pesquisa",
    "Widening participation and spreading excellence": "Ampliação da Participação e Difusão da Excelência",
}

# Nomes próprios: aparecer em inglês na mensagem não é erro.
PROPER_NAMES = (
    PROGRAMME_NAME,
    "European Research Council (ERC)",
    "Marie Skłodowska-Curie Actions (MSCA)",
    "The European Innovation Council (EIC)",
    "The European Institute of Innovation and Technology (EIT)",
    "Innovative Health Initiative",
    "The Accelerator",
    "The Pathfinder for Advanced Research",
    "Additional EIC activities",
)

_AREA_PATTERN = re.compile(r"Área:\s*(.*?)\.(?:\s+Identificador da chamada|\s*$)", re.DOTALL)


def _plain(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch)).lower()


def areas_of(descricao: str) -> List[str]:
    """As áreas em inglês da descrição gravada pela coleta do Horizon, na ordem."""
    match = _AREA_PATTERN.search(descricao or "")
    if not match:
        return []
    return [area.strip() for area in match.group(1).split(";") if area.strip()]


def translate_areas(descricao: str) -> List[str]:
    """As áreas em português, sem o nome do programa e sem as que a tabela não conhece."""
    return translate_terms(areas_of(descricao))


def translate_terms(terms: List[str]) -> List[str]:
    """Os termos que a tabela conhece, em português (sem repetir); os outros ficam de fora."""
    translated: List[str] = []
    for area in terms:
        if area == PROGRAMME_NAME:
            continue
        pt = AREAS_PT.get(area)
        if pt and pt not in translated:
            translated.append(pt)
    return translated


_ENGLISH_TERMS = sorted(
    (_plain(term) for term in AREAS_PT if term not in PROPER_NAMES),
    key=len,
    reverse=True,
)
_ENGLISH_PATTERNS = [(term, re.compile(r"(?<![a-z])" + re.escape(term) + r"(?![a-z])")) for term in _ENGLISH_TERMS]


def english_terms(text: str) -> List[str]:
    """As áreas do Horizon que ficaram em inglês no texto (vazio quando está tudo em português)."""
    plain = _plain(text)
    found: List[str] = []
    for term, pattern in _ENGLISH_PATTERNS:
        if pattern.search(plain) and not any(term in longer for longer in found):
            found.append(term)
    return found
