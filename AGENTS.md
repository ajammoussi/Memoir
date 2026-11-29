# AGENTS.md

Guidance for future coding agents working on Memoir.

## Project

Memoir is a local-first, grounded workspace memory:

- `backend/` — FastAPI API, durable worker, Postgres system of record, Qdrant vectors, local Ollama.
- `ui/` — React + Vite workspace atlas with a force-directed knowledge graph and streamed chat.
- `docs/ARCHITECTURE.md` — authoritative data model, ingestion ordering and answer contract.

The product answers only from retrieved evidence, with citations. Never invent graph edges, facts,
or citations in the client or in prompts.

## Local setup (Windows)

```bash
cd backend
docker compose up -d
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m app.workers.main
.venv/Scripts/python.exe -m uvicorn app.main:app --port 8000

cd ../ui
npm install
npm run dev -- --port 5173 --host 127.0.0.1
```

Models must remain local and small:

- chat/analysis: `ministral-3:3b`
- vision: `qwen2.5vl:3b`
- local embeddings/reranker via FastEmbed

No proprietary LLM APIs. Run `backend/scripts/check_compliance.py` after model or provider changes.

## Invariants

- Postgres is the source of truth, including entities, relations, document edges and chat.
- Qdrant stores vectors and ids only; hydrate chunk text from Postgres.
- Ingestion is two-phase: upsert the next vector version, commit Postgres, then delete stale vectors.
- A failed ingest must leave the previous searchable version intact.
- Document `version` changes only on a successful content replacement.
- `enriched_version` marks the version whose knowledge-graph enrichment completed; do not equate a
  missing relation with “no relations” while `enriching` is true.
- `/api/workspace/status` revision intentionally excludes job heartbeats. Including them makes the
  UI reload the graph and reheat the simulation on every poll.
- Keep graph node objects stable across selection changes; replacing `graphData` reheats the layout
  and causes the “glitch” users notice.
- The UI must not render zero-count placeholders while detail is loading or enriching.

## API and UI contracts

- Chat stream: `POST /api/chat/stream`, SSE events `stage`, `token`, `reset`, `done`, `error`.
- Graph: `GET /api/graph?include_entities=true` returns document and entity nodes plus mention
  edges. The UI filters low-signal entities only for the canvas.
- Citations are `[S#]`; clicking one opens the source document at the quoted chunk.
- Document detail is cached in `ui/src/data/useDocumentDetail.js`; preserve its skeleton and
  refreshing states when changing the inspector.
- Open the UI at `http://localhost:5173`; CORS is restricted to that origin.

## Verification

```bash
cd backend
.venv/Scripts/python.exe -m pytest -q
.venv/Scripts/python.exe -m pytest -q -m integration
.venv/Scripts/python.exe -m ruff check app tests scripts
.venv/Scripts/python.exe scripts/check_compliance.py

cd ../ui
npm run lint
npm run build
```

For UI changes, also drive the live page at `http://localhost:5173` and check:

- no console errors or failed requests;
- graph counts match `GET /api/graph`;
- selecting/searching/chat completion does not scatter the graph;
- delayed `GET /api/documents/{id}` shows skeletons, never `Related documents (0)` /
  `Action items (0)` / `Chunks (0)`;
- streamed chat shows tokens before completion and Stop retains partial text.

## Git and local agent state

- Work on `refactor/memoir-v2` unless asked otherwise. Do not push or add an upstream without
  explicit instruction.
- Use one-line Conventional Commit subjects and commit per logical substep.
- `.agents/`, `.claude/` and `skills-lock.json` are local tooling state: they must stay on disk for
  agents but MUST NOT be committed or pushed.
- Keep commit timestamps consistent with the branch's existing schedule; do not randomize them.
- Do not rewrite history unless explicitly asked; use the narrowest rewrite possible and verify
  `git log --all --oneline -- .agents .claude skills-lock.json` is empty afterwards.
