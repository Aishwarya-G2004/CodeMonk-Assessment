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

## Known Limitations

- **Windows only:** The `.ps1` / `.cmd` start scripts are written for Windows PowerShell. On macOS/Linux, run the equivalent commands from each script directly.
- **Groq rate limits:** The free tier allows ~200,000 tokens/day. For extended testing, set `GEMINI_API_KEY` to enable automatic fallback, or switch `LLM_PRIMARY_PROVIDER=gemini` in `.env`.
- **Web search off by default:** Requires a free [Tavily](https://tavily.com/) key. Set `WEB_SEARCH_PROVIDER=tavily` and `TAVILY_API_KEY=` in `.env` to enable it.
- **CPU embeddings:** Sentence Transformers runs on CPU by default. Set `EMBEDDING_DEVICE=cuda` if a GPU is available.

---

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full Mermaid system diagram and detailed data flow.
