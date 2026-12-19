# Repository Guidelines

Memoir is a local-first, evidence-grounded workspace memory. The backend ingests heterogeneous
files into Postgres and Qdrant, builds a knowledge graph, and answers with citations through a local
Ollama model. The React UI renders the backend graph and consumes a streaming answer contract.

## Project Overview

- **Purpose:** watch local/cloud sources, make every document searchable, connect documents through
  a stored knowledge graph, and answer only from retrieved evidence.
- **Stack:** FastAPI + async SQLAlchemy/Postgres, Qdrant, FastEmbed, local Ollama, React 19 +
  TypeScript + Vite 7 + `react-force-graph-2d`.
- **Process model:** API (`app.main:app`) and durable worker (`python -m app.workers.main`) run as
  two processes. Docker Compose provides Postgres and Qdrant only; Ollama runs on the host.
- **No proprietary LLM APIs.** Chat and vision models must be local and under 4B parameters.

## Architecture & Data Flow

Postgres is the system of record: documents, chunks, entities, relations, document edges, jobs,
chat history and cache. Qdrant stores vectors and ids only; chunk text is always re-hydrated from
Postgres. The UI never invents edges or citations.

### Ingestion

```text
source/reconcile -> jobs(ingest_file) -> extract -> summarize/topics -> chunk
  -> embed dense+sparse -> Qdrant upsert (version + 1)
  -> one Postgres transaction: replace chunks, bump version, enqueue edge rebuilds
  -> delete stale vectors -> centroid -> KG enrichment -> set enriched_version
```

The ordering is load-bearing: vectors for the new version are written before the database commit,
so a failed ingest leaves the previous version searchable. Never reverse these phases.

### Query

`/api/search`, `/api/chat`, and `/api/chat/stream` enter `retrieval/answer.py`, which runs the
LangGraph workflow in `retrieval/query_graph.py`:

```text
analyze -> retrieve (hybrid RRF) -> expand (PPR/doc edges) -> pack -> synthesize
  -> verify citations/claims -> optional single retry -> finalize
```

SSE uses `data: {json}\n\n` frames with `stage` (`searching`, `writing`), `token`, `reset`,
`done` (full `ChatResponse`), and `error`.

### Invariants

- `documents.version` changes only on a successful content replacement.
- `chunks.id = uuid5(NS, f"{doc_id}:{chunk_index}:{content_hash}")`; the Qdrant point uses the same id.
- Qdrant payloads carry ids/metadata, never chunk text.
- Only `ready` and `partial` documents are retrievable and displayed.
- `enriched_version != documents.version` means KG enrichment is still pending; the inspector must
  show skeletons/“Mapping connections…” rather than zero-count placeholders.
- `/api/workspace/status` revision is `max(documents.updated_at, doc_edges.computed_at)`. Job
  heartbeats are intentionally excluded; including them causes the UI to reload and reheat the
  graph every poll.
- Graph node ids are stable (`doc:<uuid>`, `entity:<uuid>`). Preserve node `x/y/vx/vy` when a snapshot
  refreshes; replacing `graphData` on every selection is a user-visible graph glitch.
- The UI must fit the graph with generous top padding so nodes are not hidden by the atlas header.

## Key Directories

| Path | Purpose |
| --- | --- |
| `backend/app/api/` | FastAPI routes, schemas, mappers, dependency aliases, error mapping |
| `backend/app/ingestion/` | extractors, chunker, embeddings, Qdrant indexer, pipeline, job handlers |
| `backend/app/kg/` | entities, mentions, relations, document edges, collections, actions, enrichment |
| `backend/app/retrieval/` | LangGraph query workflow, hybrid retrieval, PPR, citations, confidence, graph view |
| `backend/app/db/` | SQLAlchemy models, session factory, repositories |
| `backend/app/sources/` | local watcher, reconcile logic, cloud providers/pollers |
| `backend/app/workers/` | durable worker loop and heartbeat |
| `backend/alembic/versions/` | schema migrations; current head `d4f1c8a92b70` |
| `backend/tests/` | hermetic unit tests, real-service integration tests, eval corpus/questions |
| `backend/scripts/` | eval, seeding, reindex, debug ingest, compliance, fixture generation |
| `ui/src/` | `App.tsx`, graph canvas, components, typed API client, graph adapter, hooks, tokens/styles |
| `docs/` | architecture, answer contract and failure modes |

## Development Commands

Run backend commands from `backend/`; imports and script paths assume that CWD.

```bash
cd backend
docker compose up -d
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m app.workers.main
.venv/Scripts/python.exe -m uvicorn app.main:app --port 8000
```

POSIX uses `.venv/bin/...` instead of `.venv/Scripts/...`.

```bash
cd ui
npm ci
npm run dev -- --port 5173 --host 127.0.0.1
```

Use port 5173 explicitly. `vite.config.ts` sets no strict port; if 5173 is occupied Vite may choose
5174 and API CORS (default `http://localhost:5173`) will reject the page.

```bash
# schema
cd backend
.venv/Scripts/python.exe -m alembic revision --autogenerate -m "describe change"
.venv/Scripts/python.exe -m alembic upgrade head

# tests / lint
.venv/Scripts/python.exe -m pytest -q -m "not integration"   # 38 hermetic tests
.venv/Scripts/python.exe -m pytest -q -m integration         # 23 tests; needs PG + Qdrant
.venv/Scripts/python.exe -m ruff check app tests scripts
.venv/Scripts/python.exe scripts/check_compliance.py

# UI
cd ui
npm run typecheck
npm run lint
npm run build
```

`pytest -q` runs all 61 tests, including integration tests despite the README's “unit” label. Use
the marker expression above for a service-free run.

Operational helpers:

```bash
cd backend
.venv/Scripts/python.exe scripts/seed_demo.py tests/eval/corpus
.venv/Scripts/python.exe scripts/eval.py --no-seed --out tests/eval/report.json
.venv/Scripts/python.exe scripts/reindex.py
```

`scripts/ingest.py` writes directly through the pipeline and bypasses `allowed_roots` and KG
enrichment. Use `POST /api/ingest` or the worker when graph/theme state matters.

## Code Conventions & Common Patterns

### Backend

- Python 3.12, snake_case end-to-end, typed functions, Ruff line length 110.
- Domain records are frozen dataclasses; expose `from_row` constructors and keep ORM rows out of API
  schemas. `api/mappers.py` is the only ORM/domain-to-schema boundary.
- Request-scoped async sessions come from `db.base.get_session`; background work opens its own
  `SessionFactory()` and transaction. Never share a session across concurrent jobs.
- Repositories are grouped in `Repos` (`Repos.from_session(session)`); add new queries there rather
  than issuing SQL from routes or the pipeline.
- Raise typed `app.domain.errors.AppError` subclasses. A global handler maps them to
  `{detail, code, ...}`; do not leak raw exceptions from routes.
- FastAPI dependencies are aliases in `api/deps.py` (`ReposDep`, `IndexDep`, `LLMDep`,
  `RuntimeDep`, `SettingsDep`). Constructors should accept injectable settings/index/runtime/LLM
  for tests.
- Schema changes require an Alembic revision; do not rely on `create_all`.
- Long CPU work (hashing, parsing) may stay sync inside async handlers; do not add blocking network
  calls to the event loop.

### Frontend

- TypeScript everywhere (`*.ts` / `*.tsx`), strict mode. camelCase variables/functions, PascalCase
  components, kebab-case CSS classes. Shared API shapes live in `ui/src/types.ts`; avoid `any`.
- Shared workspace state lives in `ui/src/App.tsx`; child components are controlled. Keep derived
  graph/document data in `useMemo` with stable identities.
- All HTTP goes through `ui/src/data/api.ts`; surface failures with the typed `errorMessage` helper.
- Backend graph fields are translated only in `graphAdapter.buildGraphData` (`doc_id -> docId`,
  `collection_label -> collectionLabel`, edge `weight -> value`). Never create edges client-side.
- Use tokens/classes in `ui/src/styles/tokens.css` and `app.css`; icons come from
  `components/icons.tsx`, file glyphs from `FileIcon`. No emoji in UI controls.
- `useDocumentDetail` owns the module-level detail cache and skeleton/refreshing states. Preserve
  its “no false zero” behavior and pass the workspace revision, not a job-heartbeat revision.
- `ChatPanel` is hidden by default and opened from the top-bar Chat button; the inspector owns the
  full right rail when chat is closed. The panel uses the SSE parser in `data/api.ts`; aborting a
  stream keeps a partial message client-side only and never persists it server-side.
- The inspector **Open** action points at `GET /api/documents/{id}/file`, which serves only local
  documents inside allowed roots with inline content disposition.
- `visibleGraph` intentionally hides links below weight `0.3` and low-degree entities in knowledge
  view. Change those thresholds only with a UX reason.

## Important Files

| File | Role |
| --- | --- |
| `backend/app/main.py` | app lifespan, middleware, error handler, router registration |
| `backend/app/settings.py` | pydantic settings, `.env` in `backend/`, collection naming, cached accessor |
| `backend/app/db/models.py` | schema/constraints; migration truth is `alembic/versions/` |
| `backend/app/ingestion/pipeline.py` | two-phase ingest and KG-enrichment marker |
| `backend/app/retrieval/query_graph.py` | LangGraph nodes, retry gates, stream hooks |
| `backend/app/retrieval/answer.py` | answer/history/graph assembly, empty-workspace path |
| `backend/app/api/routes/chat.py` | blocking and SSE chat endpoints |
| `backend/app/retrieval/graph_view.py` | document/entity graph and mention edges |
| `backend/app/api/routes/graph.py` | `/api/graph?include_entities=true` |
| `backend/tests/conftest.py` | workspace/client fixtures, source purge, engine/index teardown |
| `backend/tests/fakes.py` | `FakeLLM` schema routing and `FakeCloudProvider` |
| `ui/src/types.ts` | shared API response and UI domain types |
| `ui/src/App.tsx` | workspace state, polling, selection, graph scope |
| `ui/src/ConstellationGraph.tsx` | canvas rendering, labels, camera, stable graph identity |
| `ui/src/data/api.ts` | typed HTTP/SSE client and `ApiError` |
| `ui/src/data/useDocumentDetail.ts` | detail cache, loading/refreshing/error states |
| `ui/src/components/Inspector.tsx` | document/entity inspector and enrichment UI |
| `ui/src/components/ChatPanel.tsx` | streamed chat, Stop, citations, clear |
| `ui/tsconfig.json`, `ui/vite.config.ts`, `ui/eslint.config.js` | TypeScript, build and lint configuration |
| `.github/workflows/ci.yml` | service-backed tests and UI build |

## Runtime/Tooling Preferences

- **Python:** 3.12; editable install `.venv/Scripts/pip install -e ".[dev]"`; no Makefile.
- **Node:** 20.19+ or 22.12+ for Vite 7. Use npm and the committed `ui/package-lock.json`.
- **Services:** Postgres 16 (`localhost:5432`), Qdrant 1.15.4 (`6333/6334`), Ollama (`11434`).
- **Ports:** API 8000, UI 5173. CORS defaults to `http://localhost:5173`.
- **Models:** `ministral-3:3b` (chat/analysis), `qwen2.5vl:3b` (vision); local FastEmbed models for
  dense/sparse/rerank. Keep `OLLAMA_MAX_TOKENS=700`.
- `Settings` reads only `backend/.env` (ignored). Relative `DATA_DIR`/`ALLOWED_ROOTS` resolve from
  the current working directory; run from `backend/`.
- `.env`, `.agents/`, `.claude/`, `skills-lock.json`, data, model weights and credentials are
  ignored. Never commit them.

## Testing & QA

- **Unit:** 38 hermetic tests (`pytest -q -m "not integration"`) covering chunking, citations,
  confidence, actions, edges, entity resolution, sanitization, point ids.
- **Integration:** 23 tests (`pytest -q -m integration`) with real Postgres/Qdrant/FastEmbed:
  ingest idempotency/version swap, delete cleanup, watcher paths, graph/entities/enrichment,
  chat/history/SSE, cloud resilience.
- **Fakes:** `FakeLLM` routes by schema property names (`answer`, `relations`, `actions`, `intent`,
  `summary`, `label`, `supported`). Changing a JSON schema key can silently break it.
- **Isolation:** `workspace` purges its source and vectors after each test, but a crashed test can
  leave rows. Integration edge/collection rebuilds scan all ready documents, so stale dev/eval
  documents can influence assertions. Clean leftovers before diagnosing duplicate chunk ids.
- **Eval:** `scripts/eval.py` uses 11 golden questions and a live API/worker. Full mode needs
  Ollama; `--retrieval-only` skips chat. It fails on forbidden phrases, >5% metric regression,
  `citation_validity < 1.0`, or `action_precision < 1.0`. Baselines live in
  `backend/tests/eval/BASELINE.json` / `BASELINE.md`.
- **UI:** no automated test runner. `npm run typecheck` + `npm run lint` + `npm run build`, then verify live:
  graph counts match `GET /api/graph`, selection/search/chat do not scatter the graph, delayed
  detail requests show skeletons and never `(0)` counters, SSE tokens appear before completion,
  Stop keeps partial text, citations open the quoted chunk.
- CI runs migrations, `pytest -q -m "not llm"` (all current tests), and the UI build. It does not
  run Ruff, ESLint, coverage, or deployment. Run those locally.
