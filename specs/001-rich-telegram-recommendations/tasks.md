---

description: "Task list for Mensagens Editoriais Ricas de Recomendação no Telegram"
---

# Tasks: Mensagens Editoriais Ricas de Recomendação no Telegram

**Input**: Design documents from `/specs/001-rich-telegram-recommendations/`  
**Prerequisites**: `plan.md` (required), `spec.md` (required for user stories), `research.md`, `data-model.md`, `contracts/telegram_editorial_message.md`, `quickstart.md`

**Tests**: Included per repository standard (suíte `pytest` 100% offline e independente da data do sistema, validada com `pytest` e `pytest --fake-date=2030-06-15`).

**Organization**: Tasks are grouped by user story to enable independent implementation and testing of each story.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Can run in parallel (different files, no dependencies)
- **[Story]**: Which user story this task belongs to (e.g., `US1`, `US2`, `US3`)
- Include exact file paths in descriptions

## Path Conventions

- Single Python project at repository root: `src/`, `tests/`, `docs/`

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Document configuration variables and prepare rich offline test fixtures for professors, projects, groups, and editais.

- [X] T001 [P] Add optional environment variables `RECOMENDACAO_MAX_GRUPOS` (default `3`), `RECOMENDACAO_ASSINATURA_NOME`, `RECOMENDACAO_ASSINATURA_SETOR`, `RECOMENDACAO_ASSINATURA_EMAIL`, `RECOMENDACAO_HORIZON_URL` and update `RECOMENDACAO_MAX_PROFESSORES` default (`8`) in `.env.example`
- [X] T002 [P] Expand offline recommendation fixtures with structured projects (`start_year`, `end_year`, role), research groups (`research_groups_canonical`), and sample complete/partial editais in `tests/fixtures/recomendacao/`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Extend Horizon profile extraction, group/project matching, and core editorial data models required by all user stories.

**⚠️ CRITICAL**: No user story work can begin until this phase is complete.

- [X] T003 Extend `src/recommendation/horizon_profiles.py` to define `ProjectRef` (`titulo`, `papel`, `ano_inicio`, `ano_fim`, `descricao`, `temas`), `ResearchGroup` (`nome`, `sigla`, `campus`, `descricao`, `temas`, `texto`, `hash`), add `projetos: List[ProjectRef]` and `resumo: str` (capped at 400 chars) to `Professor`, extract campus groups from `research_groups_canonical.json`, and persist/load `"grupos"` and new `Professor` fields in `registry/horizon_researchers_serra.json` with backward compatibility for older reserve files
- [X] T004 Extend `src/recommendation/matcher.py` to raise `DEFAULT_MAX_PROFESSORS` from `5` to `8`, add `RECOMENDACAO_MAX_GRUPOS` (`DEFAULT_MAX_GRUPOS = 3`), add `GroupIndicacao` (`grupo`, `score`, `evidencia`), add `projetos_relevantes: List[ProjectRef]` (up to 2 projects with highest lexical overlap) and `temas_em_comum: List[str]` to `Indicacao`, add `grupos: List[GroupIndicacao]` to `Recomendacao`, match campus `ResearchGroup`s using the same embedding + concrete-evidence criteria, and emit a `Recomendacao` whenever `bool(indicacoes or grupos)`
- [X] T005 [P] Create core editorial models, interfaces, and base fallback in `src/recommendation/editorial.py`: `ThematicLine` (`titulo`, `detalhes`), `DeadlineItem` (`data_hora`, `evento`), `EditorialBrief` (`subject`, `resumo_executivo`, `linhas`, `aderencia_campus`, `direcionamento_pratico`, `prazos`, `fluxo_continuo`, `email_duvidas`, `areas_relacionadas`, `origem_sintese`), `SignatureConfig` (loading `RECOMENDACAO_ASSINATURA_NOME`, `RECOMENDACAO_ASSINATURA_SETOR`, `RECOMENDACAO_ASSINATURA_EMAIL`, `RECOMENDACAO_HORIZON_URL` with Campus Serra defaults), `IEditorialComposer` protocol, and base `DeterministicEditorialComposer` (`origem_sintese="contingencia"`) so US1 can delegate safely without depending on Phase 4
- [X] T006 [P] Update `tests/test_recommendation_profiles.py` and `tests/test_recommendation_matcher.py` to verify `ProjectRef` period/role extraction, `ResearchGroup` extraction, backward-compatible reserve loading, default cap of 8 professors + 3 groups, and relevant project selection per professor

**Checkpoint**: Foundation ready — user story implementation can now begin.

---

## Phase 3: User Story 1 - Receber recomendação editorial completa e pronta para encaminhamento no Telegram (Priority: P1) 🎯 MVP

**Goal**: Generate and deliver rich, ready-to-forward editorial Telegram messages for every newly recommended edital (both Brazilian and Horizon Europe), enriched on demand from the main PDF when needed, with verified Horizon professor projects and campus research groups.

**Independent Test**: Run recommendation generation on a complete open edital (with funding values, thematic lines, deadlines, and contact email) plus campus professors/groups from fixtures, and verify all required sections from `contracts/telegram_editorial_message.md` appear accurately in Telegram HTML.

### Implementation for User Story 1

- [X] T007 [P] [US1] Implement on-demand main document enricher in `src/recommendation/edital_enricher.py`: inspect whether `descrição` + `cronograma` + `tags` already contain financial amounts, thematic lines, duration, and contact email; when missing and PDF attachments exist, select main edital + amendments via `src/components/sources/document_selection.py`, download with timeout, extract text via `pdfplumber` (capped to a safe character budget), and return extracted text (or `""` on any failure without raising)
- [X] T008 [US1] Implement `LLMEditorialComposer` in `src/recommendation/editorial.py` using the project's configured LLM provider (Gemini via `google-genai` by default / Mistral via `LLM_PROVIDER`) with strict JSON schema output populating `EditorialBrief` (`origem_sintese="ia"`), forbidding fabricated facts, validating `email_duvidas` literally against the edital source text, and delegating to `DeterministicEditorialComposer` on any error or missing API key (depends on T005)
- [X] T009 [US1] Implement full editorial Telegram HTML renderer in `src/recommendation/message.py` matching `contracts/telegram_editorial_message.md`: `format_professor_evidence` (using `coordena`/`coordenou` based on `ano_fim` vs `today.year`, `(YYYY–YYYY)` or `(desde YYYY)` periods, or factual areas when no projects match), `format_group_evidence`, and `render_editorial_message` (Subject, greeting, executive summary, thematic lines, campus fit + Horizon link, professors + groups, open-list note deriving `{areas_relacionadas}` from `brief.areas_relacionadas` → `elegibilidade.areas_conhecimento` → `tags` → fallback `"áreas relacionadas à chamada"`, practical guidance, deadlines, CTA with `[data]` and `[data/local/link]`, links, configurable signature, all dynamic values escaped via `html.escape`)
- [X] T010 [US1] Integrate `ResearchGroup` loading/embedding, on-demand `edital_enricher`, `IEditorialComposer` (injectable for offline testing), and `render_editorial_message` into `src/flows/recommend_flow.py` so every newly recommended edital (Brazilian and Horizon Europe) uses the editorial format
- [X] T011 [P] [US1] Create `tests/test_recommendation_editorial.py` with offline unit tests for US1: on-demand PDF enrichment (with mocked HTTP + PDF extraction), `LLMEditorialComposer` (with mocked LLM client), complete editorial HTML rendering with projects/periods/groups/CTA/signature, and Horizon Europe editorial rendering

**Checkpoint**: User Story 1 (MVP) is complete and independently testable end-to-end in preview mode.

---

## Phase 4: User Story 2 - Adaptar a mensagem com fidelidade factual para editais com dados parciais (Priority: P2)

**Goal**: Ensure zero fabricated facts (values, dates, emails, requirements, or professor projects), clean omission/adaptation for partial or continuous-flow editais, and automatic deterministic fallback when PDF enrichment or AI synthesis is unavailable.

**Independent Test**: Run editorial composition and rendering on partial editais (no thematic lines, no financial values, no contact email, continuous flow), professors without projects, empty signature overrides, PDF download failure, and LLM failure, confirming 100% factual fidelity and non-blocking delivery.

### Implementation for User Story 2

- [X] T012 [US2] Harden `DeterministicEditorialComposer` in `src/recommendation/editorial.py` (`origem_sintese="contingencia"`) to handle partial and edge-case editais purely offline from `rec.edital` (`nome`, `orgão_fomento`, `descrição`, `cronograma`, `modalidade`, `tags`, `elegibilidade`), extracting `email_duvidas` via regex validated against source text and formatting multi-milestone or continuous-flow schedules accurately
- [X] T013 [US2] Harden factual validation and clean omission rules in `src/recommendation/editorial.py` and `src/recommendation/message.py`: omit empty `linhas`, `direcionamento_pratico`, `email_duvidas`, and blank `SignatureConfig` fields without duplicate blank lines; render explicit continuous-flow notice when `fluxo_continuo=True`; format professor items using `temas_em_comum`/areas without claiming coordination when `projetos_relevantes` is empty; strip any `email_duvidas` not literally present in source text
- [X] T014 [US2] Verify and log graceful degradation paths in `src/recommendation/edital_enricher.py`, `src/recommendation/editorial.py`, and `src/flows/recommend_flow.py` so PDF errors or LLM quota/network errors automatically fall back to collected metadata and `DeterministicEditorialComposer` while recording `origem_sintese` counts in execution logs/summary
- [X] T015 [P] [US2] Add US2 offline unit tests in `tests/test_recommendation_editorial.py` covering: edital without thematic lines, continuous-flow edital, edital without funding amounts or contact email, hallucinated email rejection, professor without projects, partially/fully empty `SignatureConfig`, PDF fetch failure fallback, and LLM exception automatic deterministic contingency

**Checkpoint**: User Stories 1 and 2 both work independently with strict factual fidelity and resilient fallback.

---

## Phase 5: User Story 3 - Garantir legibilidade e entrega íntegra de recomendações extensas no Telegram (Priority: P3)

**Goal**: Dispatch each newly recommended edital as an independent editorial delivery unit, cleanly split long messages at paragraph/list-item boundaries without cutting words/URLs/HTML tags, keep deadline reminders compact, and mark each edital as sent atomically only after all its parts succeed.

**Independent Test**: Render an editorial message exceeding `3900` chars and a batch of multiple editais + reminders, simulate a `TelegramError` on part 2 of the second edital, and verify clean paragraph/line splitting with `(Parte i/N)`, intact links/HTML, edital 1 marked sent, and edital 2 left unmarked for retry.

### Implementation for User Story 3

- [X] T016 [US3] Implement `DeliveryUnit` (`kind`, `edital_link`, `edital_nome`, `parts`) and `split_editorial_parts` in `src/recommendation/message.py` respecting `PART_LIMIT = 3900` (`budget = limit - len("\n(Parte 99/99)")`), splitting only at paragraph (`\n\n`) or list-item (`\n`) boundaries without truncating words, URLs, or HTML tags, appending `\n(Parte i/N)` when `N > 1`, and building independent `DeliveryUnit`s for weekly header, each editorial edital, and compact `reminder_block`
- [X] T017 [US3] Refactor delivery and persistence loop in `src/flows/recommend_flow.py` to iterate over `DeliveryUnit`s, send all parts of each edital sequentially, call `sent.mark_sent([(unit.edital_link, unit.edital_nome)], today)` immediately after all parts of that edital succeed, and leave any failed edital unmarked without re-sending previously succeeded editais
- [X] T018 [P] [US3] Add US3 offline unit tests in `tests/test_recommendation_editorial.py` covering: long editorial message splitting into numbered parts under 3900 chars with intact URLs/list items/HTML tags, separate delivery units per edital (never mixing two editais), compact deadline reminders, and atomic per-edital `SentStore` marking when `TelegramError` occurs mid-batch or mid-multipart

**Checkpoint**: All three user stories are independently functional and verified.

---

## Phase 6: Polish & Cross-Cutting Concerns

**Purpose**: Update operational documentation and run full offline/date-independent + preview validation.

- [X] T019 [P] Update `docs/recomendacao_telegram.md` to document the new editorial message format, campus research group matching, on-demand PDF enrichment, automatic deterministic fallback, atomic per-edital delivery, and all new environment variables
- [X] T020 Run full offline test suite with both `pytest` and `pytest --fake-date=2030-06-15` to confirm zero regressions and date independence
- [X] T021 Run local preview validation commands from `specs/001-rich-telegram-recommendations/quickstart.md` (with and without AI keys, and with custom signature env vars) to visually verify the rendered Telegram editorial messages

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup (Phase 1)**: No dependencies — can start immediately (`T001`, `T002` in parallel).
- **Foundational (Phase 2)**: Depends on Setup (`T002` for updated test fixtures). `T003` → `T004`; `T005` can run in parallel with `T003`/`T004`; `T006` validates `T003`+`T004`. **BLOCKS all user stories.**
- **User Story 1 (Phase 3 — MVP)**: Depends on Foundational (`T003`, `T004`, `T005`). `T007` can run in parallel with `T008` and `T009`; `T010` integrates `T007`+`T008`+`T009`; `T011` validates US1.
- **User Story 2 (Phase 4)**: Depends on Foundational (`T005`) and integrates with `T008`/`T009` from US1. `T012` → `T013` → `T014`; `T015` validates US2.
- **User Story 3 (Phase 5)**: Depends on `T009` and `T010` from US1 (`message.py` and `recommend_flow.py`). `T016` → `T017`; `T018` validates US3.
- **Polish (Phase 6)**: Depends on Phases 3, 4, and 5 completion (`T019` can run in parallel with final test prep before `T020`–`T021`).

### Parallel Opportunities

- **Phase 1**: `T001` (`.env.example`) and `T002` (`tests/fixtures/recomendacao/`) touch different files and run in parallel.
- **Phase 2**: `T005` (`src/recommendation/editorial.py`) runs in parallel with `T003` (`horizon_profiles.py`) and `T004` (`matcher.py`).
- **Phase 3 (US1)**: `T007` (`edital_enricher.py`), `T008` (`editorial.py`), and `T009` (`message.py`) touch different modules and can be developed in parallel before `T010` (`recommend_flow.py`) wires them together.

### Parallel Example: User Story 1

```bash
# Develop independent US1 modules in parallel:
Task T007: Implement on-demand PDF enricher in src/recommendation/edital_enricher.py
Task T008: Implement LLMEditorialComposer in src/recommendation/editorial.py
Task T009: Implement editorial HTML renderer in src/recommendation/message.py
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Complete Phase 1: Setup (`T001`–`T002`)
2. Complete Phase 2: Foundational (`T003`–`T006`)
3. Complete Phase 3: User Story 1 (`T007`–`T011`)
4. **STOP and VALIDATE**: Run `pytest tests/test_recommendation_*.py` and preview mode (`TELEGRAM_BOT_TOKEN= TELEGRAM_CHAT_ID= python -m src.flows.recommend_flow`)

### Incremental Delivery

1. Setup + Foundational → Horizon projects/groups + matcher ready
2. Add User Story 1 → Complete rich editorial messages in Telegram (MVP!)
3. Add User Story 2 → Partial-data fidelity + automatic deterministic contingency
4. Add User Story 3 → Clean multipart splitting + atomic per-edital `SentStore` delivery
5. Polish → Docs + full `pytest` / `--fake-date=2030-06-15` + quickstart preview validation
