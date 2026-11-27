# VoltKart Multi-Source Chat Assistant

A chat assistant that answers questions over uploaded CSV tables and company documents (PDF, DOCX, TXT),
with a source citation for every fact.

## What it does

| Capability | Description |
|---|---|
| **Tables → SQL** | Upload CSV files; the assistant generates safe read-only SQL, executes it, and shows you the query as a citation |
| **Documents → RAG** | Upload PDF / DOCX / TXT files; retrieves relevant passages and resolves conflicting document versions automatically |
| **Hybrid** | Questions that need both tables and documents are answered from both |
| **Charts** | Ask for a bar / line / pie chart of any tabular result — renders in the chat and is included in the PDF export |
| **Web search** | Optional Tavily web search to supplement uploaded sources (requires a free key) |
| **PDF export** | Download any chat as a formatted PDF with every answer, its citations, and any charts |
| **Conversation memory** | Multi-turn follow-up questions work naturally; history is persisted across backend restarts |

## Tech stack

| Layer | Choice |
|---|---|
| Frontend | Next.js 16, TypeScript, Tailwind CSS 4, shadcn/ui, Recharts |
| Backend | Python 3.11, FastAPI, Pydantic v2, SQLAlchemy 2, Alembic |
| Database | PostgreSQL 16 + pgvector (Docker) |
| AI | Groq (primary) + Google Gemini (fallback) via OpenAI-compatible API, LangGraph, Sentence Transformers |
| Parsing | pandas, PyMuPDF, python-docx |
| SQL safety | sqlglot AST validation + read-only transactions |

---

## Running locally

Docker Desktop must be running before you start.

### Step 1 — API keys

Get a free [Groq API key](https://console.groq.com/keys) (takes ~30 seconds, no card).  
Optionally get a free [Gemini API key](https://aistudio.google.com/apikey) as a fallback.

### Step 2 — Configure

Copy the example env file and fill in your key:

```
copy .env.example .env
```

Open `.env` and set at minimum:

```
GROQ_API_KEY=gsk_...your key here...
```

Everything else works at the defaults for a local run.

### Step 3 — Start everything (single command)

```powershell
.\start.ps1
```

This opens **two windows automatically** — one for the backend, one for the frontend.  
You can also double-click `start.cmd` from File Explorer.

> **First run takes ~3-4 minutes:** Docker pulls the Postgres image, Python installs packages, npm installs dependencies. Subsequent starts take seconds.

What each window does:

| Window | Script | URL | What it runs |
|---|---|---|---|
| Backend | `start-backend.ps1` | http://localhost:8000 | Starts Docker DB → creates venv → installs deps → runs migrations → FastAPI |
| Frontend | `start-frontend.ps1` | http://localhost:3000 | npm install → Next.js dev server |

You can also start them individually in separate terminals if you prefer:
```powershell
# Terminal 1
.\start-backend.ps1

# Terminal 2
.\start-frontend.ps1
```

### Step 4 — Verify it's running

- Backend health: http://localhost:8000/health/ready → `{"status":"ready"}`
- Frontend: http://localhost:3000 → the chat UI

---

## Loading the sample data

The `assignment/VoltKart_Sample_Bundle/` folder contains 6 CSV tables and 8 documents to test with.

**Option A — via the UI:** Drag the files into the file panel in the left sidebar.

**Option B — CLI (loads everything at once):**

```powershell
cd backend
.\.venv\Scripts\python.exe -m scripts.ingest_folder ..\assignment\VoltKart_Sample_Bundle
```

---

## Viewing the database

### Option A — pgAdmin (browser GUI)

Start pgAdmin alongside the database:

```powershell
docker compose up -d
```

Open **http://localhost:5050** in your browser.

Login: `admin@voltkart.local` / `admin`

Add a server inside pgAdmin:
- **Host:** `db`
- **Port:** `5432`
- **Database:** `voltkart`
- **Username:** `voltkart`
- **Password:** `voltkart`

### Option B — GUI desktop client

Use [DBeaver](https://dbeaver.io/) (free, open-source) or [TablePlus](https://tableplus.com/) (free tier).

Create a new PostgreSQL connection:

| Field | Value |
|---|---|
| Host | `localhost` |
| Port | `5432` |
| Database | `voltkart` |
| Username | `voltkart` |
| Password | `voltkart` |

### Option C — psql in the terminal

```powershell
docker compose exec db psql -U voltkart
```

### Key tables

| Table | Contents |
|---|---|
| `public.files` | Every file you've uploaded (name, type, status) |
| `public.documents` | Extracted document metadata (title, date, family/version) |
| `public.chunks` | Text chunks with pgvector embeddings |
| `public.chat_sessions` | Chat sessions |
| `public.chat_messages` | Every message with citations, chart spec, route, status |
| `uploaded_data.*` | The CSV tables you uploaded, one Postgres table each |

---

## Clean start / reset

To delete all uploaded files, documents, tables and chat history (useful before a fresh demo):

```powershell
.\reset-app.ps1
```

---

## Tests

```powershell
# Backend (needs Postgres running)
cd backend
.\.venv\Scripts\python.exe -m pytest

# Backend evaluation tests — runs all 20 assignment questions on the live LLM (slow, burns rate limits)
$env:RUN_LLM_TESTS = "1"; .\.venv\Scripts\python.exe -m pytest tests/evaluation -v

# Frontend
cd frontend
npm run typecheck
npm run lint
npm run build
```

---

## Folder structure

```
assignment/              VoltKart sample bundle — 6 CSV tables + 8 documents
backend/
  app/
    api/routes/          HTTP endpoints: health, files, chats, export
    core/                Settings, logging, error handling
    db/                  SQLAlchemy engine + sessions
    models/              ORM models (files, documents, chunks, chats, messages)
    orchestration/       LangGraph pipeline — memory → router → engines → composer
    schemas/             Pydantic request/response schemas
    services/
      csv_processing/    CSV → typed Postgres tables with FK inference
      documents/         PDF/DOCX/TXT extraction and metadata parsing
      embeddings/        Sentence Transformers (runs locally, no API call)
      hybrid/            Answer composer for table + document questions
      llm/               Groq/Gemini client with automatic fallback
      memory/            Conversation history + standalone-question rewriting
      rag/               Vector retrieval + document version resolution
      routing/           LLM-based question router
      sql_engine/        SQL generation, AST validation, read-only execution
      web_search/        Tavily web search (optional)
      charts/            Chart spec builder (bar / line / pie)
      export/            PDF export via ReportLab
      citations/         Citation builders for tables, documents, and web results
  tests/                 Unit, integration, and evaluation tests
  scripts/               ingest_folder.py, reset_app.py
  storage/               Uploaded original files (local disk, git-ignored)
docs/
  ARCHITECTURE.md        System architecture and data flow diagram
  DATA_FINDINGS.md       Ground-truth answers computed from the sample data
  REQUIREMENTS_TRACEABILITY.md  Assignment requirement coverage
frontend/
  src/
    app/                 Next.js app router (layout, page)
    components/
      layout/            App shell, header, backend status badge
      chat/              Chat list, chat view, message rendering, markdown
      files/             File upload panel
      citations/         Citation cards
      charts/            Recharts wrapper
    lib/                 API client, type definitions, utilities
docker-compose.yml       PostgreSQL + pgvector (port 5432) + pgAdmin (port 5050)
start.ps1 / start.cmd    Single command — opens backend + frontend in two windows
start-backend.ps1        Backend only (DB → venv → migrations → FastAPI)
start-frontend.ps1       Frontend only (npm install → Next.js)
reset-app.ps1            Delete all data for a clean slate
.env.example             All available config options with descriptions
```

---

## Architecture

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full system diagram and data flow.

## Known limitations

- Web search requires a free [Tavily](https://tavily.com/) key (`WEB_SEARCH_PROVIDER=tavily` + `TAVILY_API_KEY=` in `.env`); it defaults to off.
- Groq free tier has a daily token limit. If rate-limited, set `GEMINI_API_KEY` in `.env` to enable the automatic fallback.
- The start scripts are written for Windows (PowerShell). On macOS/Linux use the equivalent shell commands from each script.
