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

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the data model, ingestion ordering, graph
semantics, answer contract and failure modes.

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
