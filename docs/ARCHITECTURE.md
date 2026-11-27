# Architecture

## Overview

```mermaid
flowchart LR
  subgraph FE[Next.js frontend - localhost:3000]
    UI[Chat UI + file panel] -->|REST / SSE| API
  end
  subgraph BE[FastAPI backend - localhost:8000]
    API[API routes] --> ING[Ingestion]
    API --> ORCH[Orchestrator - LangGraph]
    ING --> CSV[CSV processing<br/>typed tables + FK inference]
    ING --> DOC[Document processing<br/>extract, metadata, chunk]
    DOC --> EMB[Embeddings<br/>Sentence Transformers]
    ORCH --> MEM[Memory<br/>standalone-question rewrite]
    MEM --> RT[Router]
    RT -->|tables| SQL[SQL engine<br/>generate - validate - execute RO]
    RT -->|documents| RAG[RAG retriever] --> VER[Version resolver]
    RT -->|both| HYB[Hybrid]
    RT -->|web on| WEB[Web search]
    SQL & VER & HYB & WEB --> CMP[Answer composer + citations]
    CMP --> CH[Chart spec]
    API --> EXP[PDF export]
  end
  subgraph DATA[Persistence]
    PG[(PostgreSQL + pgvector - Docker)]
    FS[(Original files - local disk)]
  end
  CSV --> PG
  EMB --> PG
  ING --> FS
  MEM --> PG
  SQL --> PG
  RAG --> PG
  ORCH -.-> LLM[LLM: Groq primary,<br/>Gemini fallback]
```

## Data model (PostgreSQL)

App schema (`public`, managed by Alembic):

| Table | Purpose |
|---|---|
| `files` | One row per uploaded file: original name, kind (csv/pdf/docx/txt), size, SHA-256 (unique → dedupe), storage key, status, error |
| `data_tables` | One row per CSV-derived table: physical name in `uploaded_data`, row count, column schema (JSON), source file |
| `table_relationships` | Inferred FK edges (child table/column → parent table/column) with evidence (match ratio) |
| `documents` | One row per text document: title, family key, document date + date label, version label, supersedes, source file |
| `document_chunks` | Chunk text, page number, section heading, char offsets, `embedding vector(EMBEDDING_DIM)`, tsvector for keyword search |
| `chat_sessions` | Chat id, title, created/updated |
| `chat_messages` | Role, content, timestamps, `web_search_enabled`, route taken, citations (JSONB), chart spec (JSONB), SQL executed |

Uploaded CSVs become real typed tables in the separate `uploaded_data` schema, so joins and aggregates run in
Postgres exactly. Generated SQL may only reference that schema.

## Key decisions (recorded as they are made)

1. **Exact numbers via SQL, never via the LLM.** The LLM writes SQL; the validated query runs in a read-only
   transaction; the composer is given the result rows and must quote them. Rejected alternative: pandas
   agent / LLM reading CSV text — non-deterministic and unverifiable.
2. **Version resolution at evidence level, not by discarding old documents.** All versions stay indexed; the
   resolver groups retrieved chunks by family, orders by document date, and tells the composer which version
   is current and which facts exist only in older versions. Rejected: keeping only the newest version —
   loses facts that newer versions merely omit (Q8, Q9, Q11, Q12).
3. **Provider-agnostic LLM with failover.** Groq and Gemini both speak the OpenAI-compatible API, so one
   client calls the primary (Groq) and fails over to Gemini on rate limits/timeouts/5xx. Both free tiers.
   Rejected: Redis (no SQL joins; would add a second datastore with no requirement needing it).
4. **One database.** Postgres holds relational data, vectors (pgvector), metadata and chat memory, so
   persistence across restarts is a single guarantee.
5. **Generic ingestion.** Family/date/version are parsed from document bodies with filename fallback;
   FKs are inferred from column-name and value-containment evidence — nothing keyed to sample file names.

## Request flow (question → answer)

1. UI posts `{session_id, message, web_search}`; backend stores the user message.
2. Memory loads the last N turns of *this session only* and rewrites the question into a standalone one.
3. Router classifies: `sql`, `documents`, `hybrid`, `web`, `chat_meta` (e.g. "summarize"), and whether a chart is requested.
4. Engines gather evidence (SQL rows + query; resolved doc chunks; web results only if toggled on).
5. Composer answers strictly from evidence, attaching citation ids; unsupported → "not found in sources".
6. Assistant message + citations + chart spec are persisted, then streamed back to the UI.

## Ingestion rules (Phase 3)

| Situation | Behaviour |
|---|---|
| Same bytes uploaded again (any file name) | Detected by SHA-256; reported as `duplicate`, nothing re-created |
| CSV whose table name already exists, different content | Treated as a new export: the old table, its file and original are replaced; relationships recomputed |
| Document with a new file name | Always a new document; joins an existing family if its title matches (exact key, or >= 80% word overlap) |
| Processing fails (corrupt file, parser error) | Whole transaction rolled back (Postgres DDL is transactional); file listed as `failed` with a readable error; original kept; the same bytes can be retried |
| Foreign keys | Linked only when names agree **and** >= 95% of the child's distinct values exist in the parent key |
| Column types | Narrowest type all values satisfy; money stays exact `NUMERIC`; codes with leading zeros stay text |
| Document dates | Labelled body date ("Document/Effective/Issue Date") first; file-name date only as fallback; disagreement recorded |
| Chunks | One per section; never spans two PDF pages, so page citations are exact; header chunk keeps date/version citable |

## SQL engine (Phase 4)

```
question ──► catalog (tables, typed columns, value lists, verified join paths)
         ──► business rules: keyword search over document chunks that name table/column identifiers
             (e.g. "Revenue = ... order_status = Delivered" from DATA_DICTIONARY.md)
         ──► LLM writes one SELECT (JSON: sql, tables, explanation, assumptions | answerable=false)
         ──► validator (sqlglot AST): single read-only statement; no write/DDL/lock/INTO node anywhere
             (incl. inside CTEs); no pg_* / dblink / set_config; only upload tables; schema-qualified; LIMIT cap
         ──► executor: READ ONLY transaction, SET LOCAL ROLE voltkart_sql_reader (SELECT on upload tables
             only), statement_timeout, rolled back; rows fetched up to cap+1
         ──► on validation/database error: error text fed back to the model (max 3 attempts)
         ──► SqlAnswer: rows + executed SQL + tables + rules used  (numbers are never produced by the LLM)
```

Model choice: `openai/gpt-oss-120b` on Groq (open-weight; `llama-3.3-70b-versatile` is not offered on the
account). Free tier = 8,000 tokens/minute per model, so the client waits for the provider's `Retry-After`
(up to `LLM_RATE_LIMIT_MAX_WAIT_SECONDS`) or fails over to Gemini when configured.

## Document RAG and version resolution (Phase 5)

```
question ──► embed (bge-small-en-v1.5, local) ──► hybrid retrieval: pgvector cosine + full-text, RRF fusion
         ──► families touched (kept if within 0.12 similarity of the best family, max 3)
         ──► for EVERY version of each family, newest first:
               short version (<= RAG_FULL_DOCUMENT_MAX_CHARS): all sections, reading order ("complete")
               long version: best sections by meaning + sections containing the question's words
             each labelled LATEST / SUPERSEDED / NOT YET EFFECTIVE / UNDATED
         ──► LLM answers with [E#] markers, following explicit version rules
         ──► checks: unknown markers removed; a found answer must cite; every number must occur in the
             cited passages; an older version used must be named by its date  ──► one correction round
         ──► citations built from evidence metadata (file, date + label, version, section, page)
```

Design decision: **whole versions instead of top-k chunks for short documents.** The first design kept the
top-k chunks per version. Real-model testing showed the small embedding model ranks a mixed list section
("Location..., Compensation..., Reports to: Ananya Rao") last for "who does the role report to", so Q11's
answer was never retrieved. More fundamentally, the answer may only say "the newer version does not address
this" if the model has seen the whole newer version. Short versions are therefore shown in full; the prompt
tells the model which versions are complete and which are excerpts.

