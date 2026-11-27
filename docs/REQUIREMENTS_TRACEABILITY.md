# Requirement traceability

Every requirement from the assignment PDF (and the agreed stack), mapped to where it is implemented and how
it is tested. Status is updated at the end of each phase. "Ref" = section of the assignment PDF.

Status: ⬜ not started · 🟨 in progress · ✅ done and tested · ⛔ blocked (credential/account needed)

## Core functional requirements

| ID | Ref | Requirement | Implementation (module) | Test(s) | Phase | Status |
|---|---|---|---|---|---|---|
| R1 | Core 1 | Web chat UI; streamed or complete responses; markdown, tables, code rendered | `frontend/src/components/chat/*`; `api/routes/chats.py` (SSE stream) | Frontend build + manual walkthrough; API stream test | 6–7 | 🟨 backend: blocking + SSE streaming endpoints (`test_streaming_endpoint_sends_stages_then_message`); UI in Phase 7 |
| R2 | Core 2 | Upload CSV, PDF, DOCX, TXT from UI; files listed; usable in conversation; later uploads work | `api/routes/files.py`, `services/ingestion`, `services/storage`; `frontend/src/components/files/*` | `tests/integration/test_ingestion.py` (all 4 types, re-upload dedupe, incremental upload) | 3, 7 | 🟨 backend ✅ (`POST/GET/DELETE /files`, `test_files_api.py`); UI in Phase 7 |
| R2a | Core 2 | Validate type and size; store originals persistently; repeatable ingestion without duplicates | `services/ingestion/validators`, SHA-256 content hash unique key | unit: bad extension, oversize, same file twice | 3 | ✅ `test_validators.py`, `test_ingestion.py` (duplicate, oversize, corrupt, rollback) |
| R3 | Core 3 | Answer questions joining ≥2 CSV tables, numerically exact | `services/csv_processing` (typed tables + inferred FKs), `services/sql_engine` | Q1–Q5 vs `docs/DATA_FINDINGS.md`; unit tests for FK inference | 3–4 | ✅ typed tables + inferred FKs; text-to-SQL; **Q1–Q5 exact on the live model** (`tests/evaluation/test_sql_questions.py`) |
| R3a | Core 3 | SQL safety: SELECT-only, AST-validated, read-only txn, row limit, statement timeout | `services/sql_engine/validator`, `executor` | unit: rejects DML/DDL, multi-statement, system catalogs; limit applied | 4 | ✅ `test_sql_validator.py` (30 cases), executor: READ ONLY txn + NOLOGIN reader role + timeout + row cap (`test_sql_engine.py`) |
| R3b | Core 3 | Numbers come from SQL results, never from the LLM | Answer composer only formats values present in result rows | test: every number in answer appears in result set | 4, 6 | 🟨 numbers come only from executed SQL rows (engine returns rows, never LLM numbers); answer composer in Phase 6 |
| R4 | Core 4 | Conflicting document versions → answer from most recent document date | `services/versioning` (family + date detection), `services/rag` | Q6, Q7, Q10, Q12 | 5 | ✅ resolver labels LATEST/SUPERSEDED/NOT YET EFFECTIVE; Q6, Q7, Q10, Q12 cite latest (`test_document_questions.py`) |
| R4a | Core 4 | Fact only in older version → may answer, must name the version | versioning resolver labels evidence as `superseded`/`only-in-older` | Q8, Q9, Q11, Q12 (claim limit) | 5 | ✅ older-only facts answered with the version named (enforced in code, `older_versions_not_named`); Q8, Q9, Q11, Q12 |
| R4b | — | Generic: works for reviewer files of the same kinds; no hard-coding to sample names | family from body title + normalized filename; date from body ("Document/Effective Date") with filename fallback | unit tests with synthetic renamed docs | 3, 5 | ✅ synthetic leave-policy family in `test_rag.py`; family/date detection in `test_documents.py` |
| R5 | Core 5 | Document citations: file name, document date, page or section | chunks store `page`, `section_heading`; `services/citations` | citation-correctness tests (cited chunk contains the fact) | 3, 5–6 | 🟨 doc citations = file, date, version, section, page from evidence metadata (`test_rag.py`); chat UI in Phase 6–7 |
| R5a | Core 5 | Table citations: tables used + SQL/computation viewable by user | citation carries SQL text, tables, row count; UI expandable panel | Q1–Q5 citations contain SQL + table list | 4, 7 | 🟨 engine returns executed SQL + tables + business-rule passages; UI panel in Phase 7 |
| R5b | Core 5 | If not found in sources, say so — no invented answers | retrieval score threshold + "insufficient evidence" path in composer | Q17 (web off); unanswerable-question tests | 4–6 | 🟨 SQL + documents both refuse uncovered questions (`test_unanswerable_question_is_refused`, `test_question_not_covered_by_documents`) |
| R6 | Core 6 | Memory within a chat; resolve follow-ups ("that store", "the second one") | `services/memory` (history window + question rewriting to standalone) | Q2 (uses Q1), follow-up unit tests | 6 | 🟨 router rewrites follow-ups from persisted history (`test_chat.py::test_sql_question_then_follow_up_uses_memory`); live Q2 rewrite verified ("at that store" -> Connaught Place) |
| R6a | Core 6 | Chat history persists across backend restart | Postgres tables `chat_sessions`, `chat_messages` | ✅ `test_chat_history_survives_engine_restart` (storage layer); Q20 end-to-end in Phase 6/9 | 2, 6 | ✅ history read back by a fresh app + connection pool (`test_chat_api_lifecycle_and_persistence`); Q20 live run pending |
| R7 | Core 7 | Download button → PDF of current chat: every message in order, timestamps, citations under each answer (+ charts, web state if built) | `services/export`, `api/routes/export.py`; UI button | test: PDF text contains all messages, timestamps, citations; chart image present | 8 | ⬜ |

## Bonus requirements (only after all core work is correct)

| ID | Ref | Requirement | Implementation | Test(s) | Phase | Status |
|---|---|---|---|---|---|---|
| B8 | Bonus 8 | Per-message web-search toggle; off ⇒ no web; on ⇒ combine with uploaded data; cite title + URL | `services/web_search` (Tavily), flag stored on message | Q17, Q18; test that provider is never called when off | 6 | ⬜ (needs Tavily key) |
| B9 | Bonus 9 | Multiple chats: create, list, switch, continue with full history; no context leakage | sessions table; memory scoped by `session_id` | Q19; leakage test (chat B can't see chat A) | 6–7 | ⬜ |
| B10 | Bonus 10 | Bar / line / pie charts inline, from data, axis labels + title, values match, cited | `services/charts` (spec from SQL rows), Recharts; matplotlib in PDF | Q15, Q16, Q19 values = SQL rows | 8 | ⬜ |

## Technical constraints

| ID | Constraint | How met | Status |
|---|---|---|---|
| T1 | Backend: Python + FastAPI | `backend/app` | ✅ |
| T2 | AI layer: any; LangChain/LangGraph preferred | LangGraph for the orchestration graph (router → engines → composer) | ⬜ |
| T3 | LLM: any provider | Groq `openai/gpt-oss-120b` (verified via GET /models) + Gemini fallback; retries honour Retry-After; `test_llm_client.py` | ✅ |
| T4 | Storage survives restart | PostgreSQL in Docker (named volume) + originals on local disk (`backend/storage/`) | 🟨 configured |
| T5 | Runs locally from README on a fresh machine | README setup, `requirements.lock`, `docker compose up -d db` | 🟨 verified on dev machine; fresh-machine check in Phase 10 |
| T6 | No secrets committed; `.env.example` lists every variable | root `.env.example`, `frontend/.env.example`, `.gitignore` | ✅ |

## Deliverables

| ID | Deliverable | Where | Status |
|---|---|---|---|
| D1 | Repo with frontend, backend, AI code, meaningful commit history | this repo (git history per phase) | 🟨 |
| D2 | `evaluation/chat1.pdf`, `chat2.pdf`, `chat3.pdf` exported from the app | `evaluation/` | ⬜ (Phase 9) |
| D3 | README: setup, architecture diagram, how each requirement is met, bonus attempted, limitations | `README.md`, `docs/ARCHITECTURE.md` | 🟨 skeleton |
| D4 | Explainer video (10–15 min, user records) | — | user task |
| D5 | Preserve AI-assistant session logs (do not submit) | user keeps Claude Code logs | user task |

**Scope decision (Phase 1):** the app runs locally only, using free services (Docker Postgres, Groq free tier,
optional Tavily free tier). Hosted deployment is not an assignment requirement and is out of scope;
`backend/Dockerfile` is kept so it could be deployed later.

## Evaluation questions → requirement map

| Q | Chat | Tests | Q | Chat | Tests |
|---|---|---|---|---|---|
| 1 | 1 | R3, R5a | 11 | 2 | R4a, R5 |
| 2 | 1 | R3, R6 | 12 | 2 | R4, R4a, R5 |
| 3 | 1 | R3, R5a | 13 | 2 | R3 + R4 hybrid |
| 4 | 1 | R3 (3 joins + filters) | 14 | 2 | R3 + R5 hybrid |
| 5 | 1 | R3 (4-table join) | 15 | 1 | B10 |
| 6 | 2 | R4, R5 | 16 | 1 | B10 |
| 7 | 2 | R4, R5 | 17 | 3 | B8 off, R5b |
| 8 | 2 | R4a | 18 | 3 | B8 on, R4 |
| 9 | 2 | R4a | 19 | 1 | B9, B10, R6 |
| 10 | 2 | R4 | 20 | 2 | R6a |

Expected answers: see `docs/DATA_FINDINGS.md` §4.
