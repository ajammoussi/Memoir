# Memoir backend

Two processes share one Postgres database and one Qdrant instance:

| Process | Command |
| --- | --- |
| API | `uvicorn app.main:app --port 8000` |
| worker | `python -m app.workers.main` |

## Setup

```bash
docker compose up -d
python -m venv .venv
.venv/Scripts/pip install -e ".[dev]"     # Windows
alembic upgrade head
cp .env.example .env                      # optional overrides
```

## Processes

The worker owns the `jobs` table loop, local watchers and cloud pollers. It claims jobs with
`FOR UPDATE SKIP LOCKED`, applies 10-minute leases, retries with exponential backoff and heartbeats
every 10 seconds. Restarting it is always safe: leases expire and jobs are re-queued.

Ingestion is two-phase: vectors for `version+1` are upserted first, then a Postgres transaction
replaces chunks and bumps the version, then stale vectors are deleted. A failed ingest never loses
the previous version.

## API surface

All routes live under `/api`. Key endpoints:

```
GET  /api/health
GET  /api/workspace/status
GET  /api/documents            GET /api/documents/{id}?chunk_id=
POST /api/search               POST /api/chat
POST /api/chat/stream          GET  /api/chat/sessions/{id}
DELETE /api/chat/sessions/{id}
GET  /api/graph                GET /api/graph/entities
GET  /api/collections          GET /api/collections/{id}
GET  /api/actions
POST /api/sources              GET /api/sources
PATCH /api/sources/{id}        DELETE /api/sources/{id}?delete_documents=
POST /api/sources/{id}/reconcile
POST /api/ingest
GET  /api/jobs                 GET /api/jobs/{id}
GET  /api/events
POST /api/admin/reindex        POST /api/admin/rebuild-edges
POST /api/admin/reconcile-vectors  POST /api/admin/gc-cache
```

Local ingest paths must resolve under `ALLOWED_ROOTS` (default: `DATA_DIR`). Path escapes return
`400`.

## Configuration

See `app/settings.py`. Defaults match `docker-compose.yml`:

```
DATABASE_URL=postgresql+asyncpg://memoir:memoir@localhost:5432/memoir
QDRANT_URL=http://localhost:6333
OLLAMA_BASE_URL=http://localhost:11434
OLLAMA_CHAT_MODEL=ministral-3:3b
OLLAMA_VLM_MODEL=qwen2.5vl:3b
DATA_DIR=backend/data
```

## Development

```bash
pytest -q                      # unit tests (no services)
pytest -q -m integration       # requires postgres, qdrant, embedding models
python scripts/ingest.py path/to/file.pdf
python scripts/eval.py --retrieval-only
python scripts/check_compliance.py
```

Integration tests use a temp directory under `DATA_DIR`, create their own sources, and delete
documents, vectors and sources on teardown. Tests never touch documents outside their temp sources.

## Migrations

```bash
alembic revision --autogenerate -m "change"
alembic upgrade head
```

`0001` creates `pg_trgm` before the trigram indexes; `chat seq` adds the monotonic message order.
