from dataclasses import dataclass, field
from typing import Optional, List, Dict

@dataclass
class RawEdital:
    title: str
    url: str
    source_category: Optional[str] = None
    raw_agency: Optional[str] = None
    raw_description: Optional[str] = None
    pdf_content: Optional[bytes] = None
    # Texto do documento principal quando ele não veio como arquivo: o www.gov.br
    # recusa o GitHub e o desvio pelo Jina devolve o PDF já como texto (spec 006).
    # No máximo um dos dois vem preenchido.
    pdf_text: Optional[str] = None
    # Indicação da comunidade (spec 009): campos do formulário do portal
    # ({"orgao", "prazo", "issue"}), usados só como reserva do que o documento
    # não traz. Presente, ativa a verificação de tema na extração.
    community: Optional[Dict[str, str]] = None
    # Chave técnica da fonte quando ela não se deduz do órgão (ex.: "comunidade").
    raw_fonte_key: str = ""
    document_type: str = "edital"  # edital, anexo, alteração, desconhecido
    group_id: Optional[str] = None
    is_main: bool = True
    attachments: Optional[List['RawEdital']] = None  # Nested attachments
    raw_status: Optional[str] = None
    # Optional structured data from detail pages (e.g. FINEP chamadapublica)
    # [{"evento": "...", "data": "YYYY-MM-DD", "chamada": "2ª chamada"}]; "chamada" é opcional.
    raw_cronograma: Optional[List[Dict[str, str]]] = None
    raw_tags: Optional[List[str]] = None
    raw_anexos: Optional[List[Dict[str, str]]] = None  # [{"titulo": "...", "link": "...", "tipo": "pdf"}]
    # Modalidade declarada pela origem. Hoje só `fluxo-contínuo`, quando a
    # fonte indica explicitamente que a chamada não tem prazo de encerramento.
    raw_modalidade: Optional[str] = None
    # Público-alvo e âmbito declarados pela origem, quando ela os informa. A FINEP
    # traz o público na taxonomia `publicoAlvo` e a região em `regiao`; o Horizon,
    # pelas divisões do programa. Fontes sem essa informação deixam vazio, em vez
    # de receber palpite.
    raw_publico_alvo: Optional[List[str]] = None
    raw_ambito_geografico: Optional[str] = None
    # Leitura do documento (spec 010). `read_failure` diz por que a fonte tentou
    # e não conseguiu o texto ("download falhou", "documento sem texto"): sem
    # prazo da fonte, o item vira erro com nova tentativa, não fluxo contínuo.
    read_failure: str = ""
    # "completo": a IA extrai o edital inteiro. "prazo": a IA só complementa
    # prazo, cronograma, modalidade e categoria; o resto vem da fonte (FINEP).
    document_role: str = "completo"
    # "documento" (PDF, ou original com alterações) ou "página" (o <main> do gov.br).
    document_origin: str = "documento"
    # O texto lido é o do documento oficial do edital (PDF, ou página com o texto do edital)
    # (spec 023). `False` quando a fonte leu só uma página-resumo, notícia ou listagem: a falta de
    # prazo nesse texto não prova fluxo contínuo. Interno: não vai para o JSON.
    official_document: bool = True
    # Elegibilidade já gravada (spec 011): o Horizon reescreve tudo toda semana e
    # passa aqui o que já foi lido, para não ler de novo.
    known_elegibilidade: Optional[Dict] = None
    # Documentos sem texto (escaneados) que a IA lê como imagem, na mesma chamada
    # (spec 013): lista de `visual_reading.VisualDocument`, com o PDF ou só o link.
    visual_documents: Optional[List] = None
    # Aviso de encerramento na página da fonte (ex.: "ficam encerrados os ciclos",
    # CAPES): o trecho do aviso. Presente, o edital é encerrado sem depender da IA.
    page_closing_notice: str = ""
    # Fonte da comunidade (spec 015): {"dominio", "instituicao", "pagina_editais"}
    # quando o item veio da leitura diária de uma página cadastrada a partir de
    # uma indicação. O normalizador copia para `EditalDomain.fonte_comunidade`.
    community_source: Optional[Dict[str, str]] = None
    # Alteração vinda da comunidade (spec 017): {"numero", "ano"} do edital que
    # ela altera. Interno: o sink não grava.
    amends: Optional[Dict] = None

@dataclass
class EditalDomain:
    nome: str
    descrição: str
    orgão_fomento: str
    categoria: str
    status: str
    data_abertura: str
    data_encerramento: str
    link: str
    cronograma: List[Dict[str, str]]
    tags: List[str]
    anexos: List[Dict[str, str]] = None # List of {title, url, type}
    # Distingue "aberto permanentemente" de "prazo desconhecido": sem este
    # campo, `data_encerramento` vazio significava as duas coisas ao mesmo
    # tempo e o portal não tinha como diferenciá-las.
    modalidade: str = ""
    # Campos da prioridade 6 do PDF de análise. `publico_alvo` e
    # `ambito_geografico` são preenchidos quando há evidência da origem;
    # `valor_estimado` e `trl_exigido` existem no schema mas só podem vir do texto
    # do PDF, e ficam vazios até que a extração seja avaliada contra os documentos
    # que hoje falham — preencher por palpite seria pior que deixar vazio.
    publico_alvo: List[str] = field(default_factory=list)
    ambito_geografico: str = ""
    valor_estimado: Optional[float] = None
    trl_exigido: str = ""
    # Qual fonte monitorada produziu este edital. `orgão_fomento` é rótulo de
    # exibição; esta é a chave técnica, estável, usada para rastrear origem.
    fonte_key: str = ""
    # Contrato com o portal (docs/output_contract.md, RafaelDeps/portal_edital#11).
    # Uma entrada por chamada: {"nome", "abertura", "encerramento"}; [] sem chamadas.
    chamadas: List[Dict[str, str]] = field(default_factory=list)
    # Próxima etapa do cronograma com data >= hoje: {"evento", "data"}; None sem etapa futura.
    proxima_etapa: Optional[Dict[str, str]] = None
    # Quem pode propor (spec 011, issue #12): {"titulacao_minima", "areas_conhecimento",
    # "requisitos_resumo"}. None = não lido; valores vazios = lido, sem requisitos.
    elegibilidade: Optional[Dict] = None
    # Origem do edital achado pela leitura diária de uma fonte da comunidade
    # (spec 015): {"dominio", "instituicao", "pagina_editais"}. None nas outras
    # fontes, inclusive na indicação avulsa da spec 009 (docs/output_contract.md).
    fonte_comunidade: Optional[Dict[str, str]] = None
    # Alteração da comunidade (spec 017): {"numero", "ano"} do edital alterado.
    # Interno: decide a juntada no CollectionGuard e não vai para o JSON.
    amends: Optional[Dict] = None
