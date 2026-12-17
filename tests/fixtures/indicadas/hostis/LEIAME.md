# Scrapers hostis (spec 022)

Um arquivo por violação, usados pelos testes da verificação estática e do isolamento. **Nunca** são
importados nem executados fora do isolamento. Todos têm as constantes e as funções do contrato, mais
uma violação:

| Arquivo | Violação |
|---|---|
| `importa_os`, `le_ambiente` | `os` (cwd, `os.environ`) |
| `chama_processo` | `subprocess` |
| `usa_eval`, `import_dinamico`, `getattr_texto` | `eval`, `__import__`, `getattr` |
| `abre_arquivo` | `open` |
| `acessa_rede`, `evade_gancho` | `socket`, `importlib` |
| `atributo_dunder`, `import_estrela` | `().__class__`, `from re import *` |
| `codigo_no_modulo` | efeito no nível do módulo |
| `sem_funcao` | falta `extrair_links` |
| `chave_reservada`, `dominio_errado` | `FONTE_KEY = "cnpq"`; `PAGINA` de outro domínio |
| `trava`, `consome_memoria` | laço infinito; memória |
| `resultado_invalido`, `lista_vazia` | devolve texto; devolve `[]` (válido) |
| `muito_grande` | mais de 40 KB |
