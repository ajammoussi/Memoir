# Memoir — grounded workspace memory

Memoir watches a workspace (local folders and public cloud links), understands every format, builds
a knowledge graph in Postgres, and answers questions **only** from retrieved evidence — with
citations, related documents and an explicit “why related” explanation.

The constellation UI renders the backend graph; it never invents edges.

![Memoir workspace atlas](assets/screenshot.png)

## What it does

- **Automatic multimodal ingestion** — text, markdown, code, PDF (with OCR fallback), DOCX, PPTX,
  XLSX, CSV/TSV, images (OCR + vision caption) and audio (Whisper). Local folders are watched;
  cloud folders are polled.
- **One evidence contract** — every format becomes blocks → chunks with page/section provenance.
- **Grounded answers** — every factual sentence carries a `[S#]` citation resolving to a document,
  chunk, page and quote. Unsupported claims lower confidence and surface a warning.
- **Workspace relations** — typed document edges (`semantic`, `topic_overlap`, `entity_overlap`,
  `explicit_link`, `same_source`), PPR expansion, and relation briefs that say what a related
  document says and why it helps.
- **Persistent memory** — documents, chunks, entities, relations, themes, action items and chat
  history (with citations) live in Postgres and survive restarts.
- **Themes and actions** — Louvain collections over the document graph, and structured action items
  with exact evidence quotes.

## Demo

![Memoir demo: contract review with a cited answer](assets/memoir-demo.gif)

A vendor-renewal review: the DPA is selected in the graph, the inspector shows its summary, themes
and connections, and the chat answer cites the exact breach-notification clause. The question is
**“When must Helios notify us of a security incident?”** — the answer is the DPA’s 24-hour rule.
The recording workspace and source files live in `demo/` (kept out of git); the GIF above is the
tracked copy.

## Architecture

![Memoir system overview](docs/diagrams/overview.png)

The API and worker run as separate processes; Postgres is the system of record, Qdrant stores
vectors and ids only, and Ollama runs locally. [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) is the
single reference: system context, component responsibilities, ingestion and query flows, data
model, API, jobs, configuration, operations, failure properties and limits.

## Quickstart

Prerequisites: Python 3.12, Node 20+, Docker Desktop, [Ollama](https://ollama.com).

```bash
# 1. infrastructure
cd backend
docker compose up -d                 # postgres + qdrant
python -m venv .venv                 # if needed
.venv/Scripts/pip install -e ".[dev]"   # Windows; use .venv/bin on POSIX
alembic upgrade head

# 2. local models
ollama pull ministral-3:3b           # chat/analysis (3.8B, Apache 2.0)
ollama pull qwen2.5vl:3b             # image OCR/captions (optional)
export OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=1 OLLAMA_KEEP_ALIVE=5m

# 3. processes
python -m app.workers.main &
uvicorn app.main:app --port 8000

# 4. UI
cd ../ui && npm install && npm run dev
```

Add a source from the UI (**Add source**) or:

```bash
curl -X POST localhost:8000/api/sources \
  -H 'Content-Type: application/json' \
  -d '{"kind":"local","uri":"C:/path/to/your/notes"}'
```

Ask a question:

```bash
curl -s localhost:8000/api/chat -H 'Content-Type: application/json' \
  -d '{"query":"How does the pricing experiment relate to churn?","session_id":"demo"}'
```

The UI uses the streaming variant, `POST /api/chat/stream` (SSE: `stage`, `token`, `reset`, `done`).

## Tests and evaluation

```bash
cd backend
pytest -q                      # unit
pytest -q -m integration       # needs postgres + qdrant
python scripts/eval.py         # golden corpus -> tests/eval/report.json (needs Ollama)
python scripts/check_compliance.py
```

## Models

| Role | Model | Size |
| --- | --- | --- |
| chat / analysis / synthesis | `ministral-3:3b` | 3.8B |
| vision / OCR captions | `qwen2.5vl:3b` | 3.75B |
| dense embeddings | `BAAI/bge-small-en-v1.5` (FastEmbed) | 384-d |
| sparse | `Qdrant/bm25` (FastEmbed) | — |
| reranker | `Xenova/ms-marco-MiniLM-L-6-v2` (FastEmbed) | — |

No proprietary LLM APIs are used; `scripts/check_compliance.py` enforces this and writes
`COMPLIANCE.md`.

## Layout

```
backend/   FastAPI + worker, Postgres schema (Alembic), ingestion, KG, retrieval
ui/        React + TypeScript + Vite workspace UI
docs/      architecture
```
