# VoltKart Multi-Source Chat Assistant

> A full-stack AI assistant that answers natural-language questions over uploaded CSV tables and company documents — with a verifiable source citation for every fact, multi-version document conflict resolution, interactive charts, and PDF export.

![Python](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115-009688?logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=next.js&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16+pgvector-4169E1?logo=postgresql&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-orchestration-FF6B6B)

---

## Overview

VoltKart Assistant lets you upload any combination of CSV data files and policy/reference documents, then ask plain-English questions. The system automatically routes each question to the right engine, computes the answer, and returns it with pinned citations so every fact is traceable.

```
User question
     │
     ▼
  Router (LLM)
     │
     ├──► SQL Engine      → generates & executes read-only PostgreSQL query  → [T1] citation
     ├──► RAG Engine      → vector-retrieves document passages, resolves     → [E1] citation
     │                      conflicting versions (latest wins, older flagged)
     ├──► Hybrid          → SQL + RAG combined into one cited answer         → [T1][E1]
     ├──► Web Search      → optional Tavily search                           → [W1] citation
     └──► Conversation    → summarises prior turns from memory
```

---

## Features

| Feature | Description |
|---|---|
| **Text-to-SQL** | LLM-generated PostgreSQL queries with sqlglot AST validation and read-only execution; never modifies your data |
| **Document RAG** | Semantic vector search over PDF, DOCX, and TXT files with automatic detection and resolution of multi-version document families |
| **Hybrid answers** | Questions that span both tables and documents (e.g. checking an order against a return policy) are answered from both in a single response |
| **Citation engine** | Every sentence in every answer carries a pinned `[T#]`, `[E#]`, or `[W#]` marker; sources are expanded inline below each message |
| **Version resolution** | Multiple versions of the same document (e.g. three return policy PDFs dated 2024, 2025, 2026) are ranked by date; the latest wins and older versions are flagged explicitly |
| **Charts** | Ask for a bar, line, or pie chart of any tabular result — rendered live in the chat and embedded in PDF exports |
| **PDF export** | Download any chat as a formatted PDF including every answer, its citations, SQL queries, result rows, and charts |
| **Conversation memory** | Multi-turn follow-up questions are resolved against prior context; full history persists across backend restarts |
| **Web search** | Optional Tavily integration for questions that require information outside the uploaded files |
| **Dual LLM** | Groq (primary) with automatic failover to Google Gemini — both free tiers, no credit card required |
| **Local embeddings** | Sentence Transformers run entirely in the backend process; no external embedding API or cost |

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | Next.js 16, TypeScript, Tailwind CSS 4, shadcn/ui, Recharts |
| **Backend** | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| **Orchestration** | LangGraph (stateful question-answering pipeline) |
| **Database** | PostgreSQL 16 + pgvector extension (Docker) |
| **LLM** | Groq API (primary) + Google Gemini API (fallback) via OpenAI-compatible client |
| **Embeddings** | `BAAI/bge-small-en-v1.5` via Sentence Transformers (local, CPU) |
| **Document parsing** | PyMuPDF (PDF), python-docx (DOCX), plain text (TXT) |
| **SQL safety** | sqlglot AST validation + PostgreSQL read-only transactions |

---

## Prerequisites

| Requirement | Version | Notes |
|---|---|---|
| Python | **3.11** | Use `py -3.11` on Windows |
| Node.js | 20+ | npm included |
| Docker Desktop | Any recent | Must be running before launch |
| Groq API key | Free | [console.groq.com/keys](https://console.groq.com/keys) — no card required |
| Gemini API key | Free, optional | [aistudio.google.com/apikey](https://aistudio.google.com/apikey) — used as fallback |

---

## Quick Start

### 1. Clone and configure

```bash
git clone https://github.com/Aishwarya-G2004/CodeMonk-Assessment.git
cd CodeMonk-Assessment
copy .env.example .env
```

Open `.env` and set your API key:

```env
GROQ_API_KEY=gsk_...
# Optional fallback (recommended to avoid rate limits):
GEMINI_API_KEY=...
```

### 2. Start the application

```powershell
.\start.ps1
```

This opens two windows automatically:

| Window | URL | What it does |
|---|---|---|
| Backend | http://localhost:8000 | Starts Docker DB → Python venv → migrations → FastAPI |
| Frontend | http://localhost:3000 | npm install → Next.js dev server |

> **First run:** Docker pulls the Postgres image and npm installs dependencies — allow ~3 minutes. Subsequent starts take under 10 seconds.

You can also start each service individually:

```powershell
.\start-backend.ps1   # Terminal 1
.\start-frontend.ps1  # Terminal 2
```

### 3. Verify

```
GET http://localhost:8000/health/ready
→ {"status": "ready", "db": "connected", "pgvector": "ready"}
```

Then open **http://localhost:3000**.

### 4. Load sample data

```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.ingest_folder ..\assignment\VoltKart_Sample_Bundle
```

This ingests 6 CSV tables and 8 documents (policies, job descriptions, warranty terms) from the included sample bundle. You can also drag files directly into the UI.

---

## Project Structure

```
CodeMonk-Assessment/
│
├── assignment/                      # Sample data bundle (6 CSVs + 8 documents)
│
├── backend/                         # Python 3.11 / FastAPI
│   ├── app/
│   │   ├── api/routes/              # Endpoints: /health, /files, /chats, /export
│   │   ├── core/                    # Config, logging, error handling
│   │   ├── db/                      # SQLAlchemy engine + session factory
│   │   ├── models/                  # ORM: files, documents, chunks, chats, messages
│   │   ├── orchestration/           # LangGraph pipeline + ChatService
│   │   ├── schemas/                 # Pydantic request/response models
│   │   └── services/
│   │       ├── csv_processing/      # CSV → typed Postgres tables + FK inference
│   │       ├── documents/           # PDF/DOCX/TXT extraction + metadata parsing
│   │       ├── embeddings/          # Sentence Transformers (local, no API)
│   │       ├── sql_engine/          # Text-to-SQL + AST validation + execution
│   │       ├── rag/                 # Vector retrieval + version resolver
│   │       ├── hybrid/              # Multi-source answer composer
│   │       ├── routing/             # LLM question router
│   │       ├── memory/              # Conversation history + question rewriting
│   │       ├── citations/           # Citation builders (table, document, web)
│   │       ├── charts/              # Chart spec builder (bar/line/pie)
│   │       ├── export/              # PDF generation via ReportLab
│   │       ├── web_search/          # Optional Tavily integration
│   │       └── llm/                 # Groq + Gemini client with auto-fallback
│   ├── alembic/                     # Database migrations
│   ├── tests/                       # Unit + integration + evaluation tests
│   ├── scripts/                     # ingest_folder.py, reset_app.py
│   └── storage/                     # Uploaded originals (local disk, git-ignored)
│
├── frontend/                        # Next.js 16 / TypeScript
│   └── src/
│       ├── app/                     # App router (layout, page)
│       ├── components/
│       │   ├── layout/              # App shell, header, backend status badge
│       │   ├── chat/                # Chat list, message view, markdown renderer
│       │   ├── files/               # File upload panel
│       │   ├── citations/           # Citation cards (expandable)
│       │   └── charts/              # Recharts wrapper
│       └── lib/                     # API client, type definitions, utilities
│
├── docs/
│   ├── ARCHITECTURE.md              # System architecture and data flow
│   ├── DATA_FINDINGS.md             # Ground-truth answers from the sample data
│   └── REQUIREMENTS_TRACEABILITY.md # Requirement coverage matrix
│
├── docker-compose.yml               # PostgreSQL 16 + pgvector (5432) + pgAdmin (5050)
├── start.ps1 / start.cmd            # Single-command launcher (opens 2 windows)
├── start-backend.ps1                # Backend launcher
├── start-frontend.ps1               # Frontend launcher
├── reset-app.ps1                    # Wipe all data for a clean demo
└── .env.example                     # All configuration options with documentation
```

---

## API Reference

| Method | Endpoint | Description |
|---|---|---|
| `GET` | `/health/ready` | Health check — DB and pgvector status |
| `GET` | `/files` | List all uploaded files |
| `POST` | `/files` | Upload one or more files (CSV, PDF, DOCX, TXT) |
| `DELETE` | `/files/{id}` | Delete a file and its processed data |
| `GET` | `/chats` | List all chat sessions |
| `POST` | `/chats` | Create a new chat session |
| `GET` | `/chats/{id}` | Get a chat with its full message history |
| `POST` | `/chats/{id}/messages` | Send a message and get a cited answer (SSE stream) |
| `PATCH` | `/chats/{id}` | Rename a chat session |
| `DELETE` | `/chats/{id}` | Delete a chat session |
| `GET` | `/chats/{id}/export.pdf` | Export chat as a formatted PDF |

---

## Configuration

Key variables in `.env` (see `.env.example` for the full list with descriptions):

| Variable | Default | Description |
|---|---|---|
| `GROQ_API_KEY` | — | **Required.** Groq API key for the primary LLM |
| `GEMINI_API_KEY` | — | Optional fallback when Groq rate-limits |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Primary model ID |
| `GROQ_ROUTER_MODEL` | `openai/gpt-oss-20b` | Lighter model used for routing calls |
| `DATABASE_URL` | `postgresql+psycopg://voltkart:voltkart@localhost:5432/voltkart` | Matches docker-compose defaults |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Sentence Transformers model |
| `RAG_TOP_K` | `8` | Chunks retrieved per document query |
| `SQL_MAX_ATTEMPTS` | `3` | SQL self-correction retries |
| `WEB_SEARCH_PROVIDER` | `none` | Set to `tavily` to enable web search |
| `TAVILY_API_KEY` | — | Required if `WEB_SEARCH_PROVIDER=tavily` |

---

## Database Access

**pgAdmin (browser)** — start with `docker compose up -d`, open http://localhost:5050

```
Login:    admin@voltkart.local / admin
Host:     db  |  Port: 5432  |  Database: voltkart  |  User: voltkart  |  Password: voltkart
```

**Desktop client** (DBeaver / TablePlus) — connect to `localhost:5432`, database `voltkart`, credentials `voltkart / voltkart`

**psql:**
```bash
docker compose exec db psql -U voltkart
```

Key schemas: `public` (files, documents, chunks, chats, messages) · `uploaded_data` (your CSV tables, one per file)

---

## Running Tests

```powershell
# Backend unit + integration tests (requires Postgres running)
cd backend
.\.venv\Scripts\python.exe -m pytest

# Evaluation tests — runs all sample questions against the live LLM
$env:RUN_LLM_TESTS = "1"
.\.venv\Scripts\python.exe -m pytest tests/evaluation -v

# Frontend type checking, linting, and build verification
cd frontend
npm run typecheck && npm run lint && npm run build
```

---

## Resetting the Application

To wipe all uploaded files, processed data, and chat history (e.g. before a recording):

```powershell
.\reset-app.ps1
```

---

## Requirements Coverage

### Core requirements (all 7 built)

| # | Requirement | How it is met |
|---|---|---|
| 1 | **Chat interface** | Next.js frontend with markdown rendering, streaming responses, and formatted tables/code via `react-markdown` + `remark-gfm` |
| 2 | **File upload** | Drag-and-drop file panel uploads CSV, PDF, DOCX, TXT; files are listed with ingestion status; uploading additional files mid-chat is supported |
| 3 | **Questions over related tables** | LLM generates a PostgreSQL SELECT with explicit JOINs across uploaded tables; sqlglot validates the AST; query runs in a read-only transaction; results are exact |
| 4 | **Questions over dated documents** | Documents are grouped into version families by title similarity; versions are ranked by document date; the latest value wins on conflicts; facts that exist only in older versions are answered from that version with the date named explicitly |
| 5 | **Citations on every answer** | Every sentence carries a `[T#]`, `[E#]`, or `[W#]` marker; clicking the marker expands a citation card showing the SQL query + result rows (table facts) or the filename, document date, section, and passage (document facts) |
| 6 | **Conversation memory** | The last N turns are stored in PostgreSQL and injected into every routing and answering call; the router rewrites follow-up questions into standalone questions using prior context; history survives a backend restart |
| 7 | **Chat export** | Export button generates a PDF via ReportLab containing every message with timestamps, cited SQL queries and result rows, document passages, and embedded chart images |

### Bonus features (all 3 built)

| # | Bonus feature | How it is met |
|---|---|---|
| 8 | **Web search toggle** | Per-message toggle in the chat UI; when off the router never selects the web route; when on, Tavily results are fetched and cited with `[W#]` including source title and URL; web facts can be combined with document answers in one reply |
| 9 | **Multiple chats** | Sidebar lists all chat sessions; new chats can be created, renamed, and deleted; switching between chats loads the full independent history; sessions never share context |
| 10 | **Charts** | The router detects chart requests and sets a chart type (bar/line/pie); the SQL engine returns the data; a Recharts component renders the chart inline in the chat; charts are embedded in PDF exports; all chart values carry the same `[T#]` citations as the underlying answer |

---

## Known Limitations and Future Improvements

### Current limitations

- **Windows scripts only:** `start.ps1` and the `.cmd` files target Windows PowerShell. On macOS/Linux, run the backend and frontend manually using the commands inside each script.
- **LLM rate limits:** Groq free tier allows ~200,000 tokens/day. With both `GROQ_API_KEY` and `GEMINI_API_KEY` set, the system automatically falls back to Gemini when Groq is exhausted.
- **Web search requires Tavily:** Set `WEB_SEARCH_PROVIDER=tavily` and `TAVILY_API_KEY` in `.env`. Without a key, web search is silently disabled.
- **CPU-only embeddings:** Sentence Transformers runs on CPU by default; first query after a cold start takes a few seconds while the model loads. Set `EMBEDDING_DEVICE=cuda` for GPU acceleration.
- **Hybrid routing sensitivity:** Questions that subtly require both a table lookup and a document rule occasionally route as SQL-only or document-only, missing part of the answer. Rephrasing the question ("check order X against the return policy") reliably triggers the hybrid route.
- **No streaming mid-answer:** Answers are assembled fully on the backend before being returned; there is no token-by-token stream to the UI.

### What I would improve with more time

1. **Streaming responses** — pipe each LLM token to the frontend via Server-Sent Events so long answers appear progressively rather than all at once.
2. **Self-correcting SQL with schema feedback** — when a generated query fails, re-send the Postgres error message and the exact column types from `information_schema` so the model has precise information to fix the query, rather than just the error string.
3. **Smarter version resolution** — currently uses string similarity to group documents into families. A short LLM call to confirm family membership would eliminate false groupings when document titles differ significantly across versions.
4. **Re-ranking retrieved chunks** — add a cross-encoder re-ranker (e.g. `ms-marco-MiniLM`) after the initial vector retrieval to improve passage relevance before sending to the LLM.
5. **User authentication and multi-tenancy** — right now all uploads and chats are shared in one namespace. Adding user sessions would let multiple people use the same instance independently.
6. **macOS/Linux setup scripts** — convert the PowerShell start scripts to a `Makefile` or shell scripts so the project runs with a single command on all platforms.
7. **Evaluation harness** — automate the 20 assignment questions end-to-end and compare answers against ground-truth values, so regressions from prompt or model changes are caught immediately.

---

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full Mermaid system diagram and detailed data flow.
