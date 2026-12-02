# Memoir architecture

Memoir is a local-first, grounded workspace memory. It watches local folders and cloud links,
normalizes every format into one evidence contract, builds a knowledge graph in Postgres, and
answers questions only from retrieved evidence. Every answer carries citations to document chunks
and can include related-document explanations, confidence, warnings and missing-evidence terms.

This document is the canonical architecture reference.

![Memoir system overview: sources feed a worker, Postgres and Qdrant back the API, and the React client renders answers with citations](diagrams/overview.png)

## 1. Purpose and scope

One workspace per deployment. No authentication or multi-tenancy. Video is out of scope.

External actors and systems:

- **User** using a desktop web browser.
- **Local filesystem** folders registered as watched sources.
- **Google Drive / OneDrive** shared folders accessed through provider APIs (optional).
- **Ollama** running on the host for local chat, structured extraction and vision captions.
- **Docker Compose** running PostgreSQL and Qdrant.
- **API process**, **worker process** and **React UI** running natively in development.

No proprietary LLM APIs are used. Chat and vision models are local and under 4B parameters.

## 2. Principles

- **One writer per fact.** Postgres owns documents, chunks, entities, relations, document edges,
  jobs and chat. Qdrant owns vectors only. No Redis.
- **Derived data is rebuildable.** Vector points, centroids, document edges, collections and
  relation briefs can be dropped and rebuilt from Postgres + files.
- **Every relation has provenance.** `(subject, predicate, object)` always carries `doc_id`,
  `chunk_id`, offsets, extractor and confidence. Document edges carry the evidence that produced
  them.
- **Retrieve evidence, then explain relations.** The LLM never invents a connection; it narrates a
  `RelationBrief` derived from stored edges.
- **Failures are states.** Every job has `queued/running/succeeded/failed` and an error string.
  Unknown citations are removed, weak claims lower confidence, missing evidence is stated.

## 3. Runtime topology

| Process / service | Role | Default address |
| --- | --- | --- |
| React UI | Single-page workspace UI, graph canvas, chat, inspector | `http://localhost:5173` |
| FastAPI API | HTTP/SSE surface, query workflow, graph/memory reads | `http://localhost:8000` |
| Worker | Durable job loop, source supervisors, ingestion, KG enrichment | no port |
| PostgreSQL | System of record, job queue, chat history, cache, events | `localhost:5432` |
| Qdrant | Dense + sparse vector index and document centroids | `localhost:6333` |
| Ollama | Local chat/analysis/vision model server | `localhost:11434` |

The API and worker are separate Python processes. They do not call each other directly. Work is
handed off through the `jobs` table in Postgres. Both processes use the same Postgres database and
Qdrant collections. `docker compose up -d` starts only Postgres and Qdrant; Ollama runs on the host
and API/worker/UI are started separately.

### 3.1 Component responsibilities

**React UI**

- TypeScript + React 19 + Vite 7 single-page application.
- Three-column desktop workspace: document/theme/action library, knowledge-graph canvas, and a
  full-height document/entity inspector. The top-bar Chat button opens a collapsible streamed-chat
  panel above the inspector.
- Fetches documents, collections, actions, workspace status, health and graph snapshots from the API.
- Polls `/api/workspace/status` every 3 seconds and `/api/health` every 15 seconds.
- Renders document and entity nodes with a custom `react-force-graph-2d` canvas.
- Opens document details from the graph, library, search, citations and action items.
- Streams chat over SSE and renders citations, confidence, warnings, related documents and graph
  highlights.
- Keeps a local detail cache with loading/refreshing states so zero-count placeholders are not shown
  before a detail request completes.

**FastAPI API**

- Stateless HTTP interface under `/api`.
- Runs the LangGraph retrieval/answer workflow for chat and search.
- Reads graph projections, document details, themes and action items from Postgres.
- Serves SSE frames for streamed chat.
- Enqueues ingestion/admin jobs in Postgres; does not execute ingestion itself.
- Serves documents and graph reads from Postgres even when Ollama or Qdrant is unavailable.

**Worker**

- Long-running durable job loop with source supervisors for local watchers and cloud pollers.
- Claims queued jobs from Postgres with leases and dispatches them to job handlers.
- Handles ingestion, reindex, delete, source reconcile, vector reconciliation, cache cleanup, edge
  rebuilds and collection rebuilds.
- Executes the ingestion pipeline and post-ingest knowledge-graph enrichment.
- Writes pipeline events and worker heartbeats.

**Postgres repositories**

All database access is grouped into repositories bundled by `Repos.from_session(session)`. The API
uses request-scoped sessions; the worker opens its own session/transaction per job step.

**Qdrant index**

Stores vectors and identifiers only. Chunk text, offsets and provenance are hydrated from Postgres.
Collection names are versioned by embedding model and embedding version.

## 4. Module layout

```
backend/app/
  main.py, settings.py
  api/            schemas, mappers, deps, routes/*
  domain/         enums, DTOs, errors
  db/             base, models, repositories/*
  ingestion/      extractors/*, chunker, embeddings, indexer, enrich, pipeline, jobs
  kg/             topics, entities, resolve, relations, edges, collections, actions, service
  retrieval/      query_graph (LangGraph), hybrid, rerank, expand, ppr, context, citations,
                  confidence, prompts, graph_view, answer
  sources/        local watcher, reconcile, supervisor, cloud/{base,links,gdrive,onedrive,poller}
  llm/            ollama client + structured-output schemas
  workers/        main, heartbeat
```

## 5. Data model

### 5.1 Domain records

- **Source**: a local folder, Google Drive folder, OneDrive folder or upload.
- **Document**: one indexed file with path, modality, content hash, parser version, embedding
  version, status, summary, topics, chunk count and version.
- **Chunk**: evidence unit with text, contextual embedding text, token count, character offsets,
  page range and section path.
- **Entity**: typed named entity plus aliases.
- **Mention**: entity surface form located in a chunk with offsets and confidence.
- **Relation**: subject/predicate/object with document, chunk, offsets, extractor and confidence.
- **Document edge**: typed relationship between two documents with weight and provenance.
- **Collection/theme**: a Louvain community over document edges with label, summary and members.
- **Action item**: structured task/deadline/decision/follow-up/commitment with evidence quote,
  optional due date/owner and status.
- **Job**: durable queued/running/succeeded/failed/cancelled work item.
- **Chat message**: user or assistant message with citations, related documents, graph snapshot,
  confidence and warnings.

Document statuses: `pending`, `processing`, `ready`, `partial`, `failed`, `deleted`. Only `ready`
and `partial` documents are retrievable and displayed.

### 5.2 Postgres — system of record

Tables: `sources`, `documents`, `chunks`, `entities`, `entity_aliases`, `mentions`, `doc_entities`,
`relations`, `doc_edges`, `collections`, `collection_members`, `document_actions`, `jobs`,
`chat_sessions`, `chat_messages`, `cache_entries`, `pipeline_events`, `worker_heartbeats`.

Invariants:

- `documents.version` increments only on a successful replace.
- `chunks.id = uuid5(NS, f"{doc_id}:{chunk_index}:{content_hash}")`, and the Qdrant point id is the
  chunk id. Re-ingesting unchanged content produces identical ids.
- `doc_edges` stores one canonical row per pair and kind with `src_doc_id < dst_doc_id`.

### 5.3 Qdrant — vector index

- `memoir__bge_small_en_v1_5__v1__chunks`: named `dense` (384-d cosine) + `sparse` (BM25/IDF), one
  point per chunk.
- `memoir__bge_small_en_v1_5__v1__centroids`: one point per document, used only for semantic
  document edges.

Payloads carry `doc_id`, `chunk_id`, `doc_version`, `source_id`, `modality`, `mime_type`,
`page_start`, `page_end`, `section_path`, `content_hash` — never chunk text. Retrieval hydrates text
from Postgres and drops vectors whose `doc_version` differs from `documents.version`.

Collection names are versioned by embedding model and version, so a model change never mixes
vector spaces.

## 6. Ingestion

![Ingestion flow: scan, extract, summarize, chunk, embed, commit, then enrich the graph](diagrams/ingestion-flow.png)

### 6.1 Source registration and scanning

1. User registers a local path or cloud link through the UI or API.
2. API validates local paths against configured allowed roots and upserts a source.
3. API enqueues a source reconcile or poll job.
4. Worker supervisor scans the source and compares files to existing documents by source + URI and
   content hash.
5. New/modified files get ingest jobs; unchanged files are left alone; moves preserve document
   identity; files missing after a complete scan are deleted; transient cloud failures suppress
   deletion.

Update/delete semantics:

| Event | Detection | Action |
| --- | --- | --- |
| new | `(source, uri)` absent | insert `pending`, enqueue ingest |
| modified | raw hash differs | two-phase replace, version+1, re-embed |
| touch only | hash equal | update mtime, no re-embed |
| moved | same hash, new URI | update URI in place, keep chunks/vectors |
| deleted | missing after a complete scan | `status=deleted`, delete vectors/graph rows |
| cloud transient | 429/5xx/timeout | scan `complete=False`, no deletion |

Provider files are downloaded into a local cache before ingestion. Incomplete cloud scans never
imply deletion.

### 6.2 File ingestion

1. Worker claims an `ingest_file` job.
2. Extract the file into a normalized `ParsedDocument` with text, blocks, sections, pages, character
   offsets, metadata and warnings.
3. Summarize the document and extract topics.
4. Chunk the text structurally with overlap and a deterministic contextual prefix.
5. Embed chunks with dense and sparse models.
6. Upsert new-version vectors into Qdrant before the database commit.
7. In one Postgres transaction: replace chunks, increment document version, update status/summary/
   topics, enqueue per-document and global edge rebuilds, log an ingest event.
8. Delete stale vectors for the previous version and upsert the document centroid.
9. Run knowledge-graph enrichment and write the document's `enriched_version`.

Two-phase ordering is the core safety property: vectors for the new version are written before the
database commit, and the previous version stays searchable until that commit succeeds. A
`reconcile_vectors` job deletes points with `doc_version > documents.version` or chunk ids that no
longer exist.

Extractors produce `ParsedDocument(text, blocks, metadata, warnings, partial)`; blocks carry page,
section path and character offsets. Text, markdown, code, PDF (PyMuPDF4LLM with OCR fallback),
DOCX, PPTX, XLSX, CSV/TSV, images (OCR + VLM caption with EXIF allowlist) and audio (faster-whisper)
are supported.

Chunking is structure-aware: 400–600 tokens, 10–15% overlap, tables/code/lists split only when they
exceed the hard maximum, deterministic contextual prefix in `embed_text`.

Every extractor output is sanitized once (control characters, bidi overrides, agent-control
tokens). Media results are cached in `cache_entries` keyed by content hash + model + prompt version.

### 6.3 Knowledge-graph enrichment

1. Extract entities/mentions from chunks.
2. Resolve aliases and fuzzy matches into existing or new entities.
3. Extract typed relations from chunks.
4. Replace document entity/mention/relation rows.
5. Extract action items and validate evidence quotes.
6. Recompute entity counts.
7. Mark the document version as enriched.

Entities use GLiNER zero-shot NER plus high-precision regex for metrics, documents and dates-as-
attributes. Resolution is exact alias → exact name → type-constrained trigram + rapidfuzz. Scores
≥88 merge, 72–88 create a new entity plus a `candidate` alias, different types never merge, and
fuzzy matches never enter the exact alias table.

Relations use Ollama structured output plus rules, validated against the chunk text, cached by
chunk hash + model + prompt version and capped per chunk.

Document edges are rebuilt separately from:

- semantic centroid similarity;
- topic overlap (IDF-weighted Jaccard);
- entity overlap (IDF-weighted Jaccard);
- explicit markdown/wikilinks;
- same-source membership.

Edges are capped per document/kind with deterministic tie-breaking. Collections are Louvain
communities over the document graph. Actions use LLM extraction with evidence-quote validation and
a rule fallback, deduped by `sha256(normalized text)`, capped at 10 per document.

Postgres is chosen over Neo4j because the graph must join to citations transactionally and the
workload is 1–2 hop evidence-linked expansion on a single laptop. If the product later needs
arbitrary-depth analytics or >50k documents, project these tables into a read-only Neo4j via an
outbox; never dual-write inside the ingest transaction.

## 7. Query and answer

`retrieval/query_graph.py` is a LangGraph state machine, compiled per request.

![Query flow: analyze, retrieve, expand, then pack, synthesize, verify and finalize](diagrams/query-flow.png)

No LLM routing. Nodes are deterministic Python; the conditional is code.

### 7.1 Search

`POST /api/search` runs analyze → dense + sparse retrieval with reciprocal-rank fusion → hydration
from Postgres with stale-version filtering → cross-encoder rerank → bounded personalized-PageRank
expansion → hits, related documents and a graph snapshot. No LLM answer synthesis occurs on this
path.

### 7.2 Chat

`POST /api/chat` and `POST /api/chat/stream` run the same LangGraph workflow:

1. **Analyze**: Ollama structured output for intent/entities/keywords/hop budget, cached 1 hour,
   deterministic fallback.
2. **Retrieve**: dense + sparse prefetch with RRF, hydrate from Postgres, cross-encoder rerank.
3. **Expand**: seeds = top docs + entity anchors; bounded subgraph; personalized PageRank; top 5
   related documents with two evidence chunks each.
4. **Pack**: max 10 evidence chunks, max 5 related briefs, max 10 actions for action intent, token
   budget 5000, history trimmed to start at a user turn. Theme/list questions also get a
   `<collections>` block (label, size, summary) as organizational metadata; action items are mapped
   to the `[S#]` evidence chunk that backs their quote.
5. **Synthesize**: system prompt forbids outside knowledge, requires `[S#]` per factual sentence and
   demands explicit liaison statements for related documents. Evidence is a fenced user block,
   escaped, never a system message.
6. **Verify**: citation validation (grouped `[S1, S2]` tags normalized, unknown tags removed),
   claim support (lexical overlap plus value-normalized numbers, so `$2.9M` matches `$2.9 million`),
   related-document coverage, and a lead-in check that rejects "… are as follows:" style answers.
   One bounded retry with stricter instructions when those gates fail.
7. **Finalize**: remove unknown citations, append deterministic paragraphs for any related document
   or action item the answer omitted, and compute warnings, missing terms and confidence.

Confidence is `0.40*retrieval + 0.20*coverage + 0.15*graph + 0.15*verification + 0.10*analysis`,
with every component returned. The answer is persisted with citations, related documents, graph
snapshot, confidence and warnings; the UI receives the same structure.

### 7.3 Streaming chat

`POST /api/chat/stream` returns `text/event-stream` frames:

- `stage`: `searching` or `writing`;
- `token`: incremental answer text;
- `reset`: clear partial text before a verifier retry;
- `done`: full chat response;
- `error`: code and message.

The UI appends tokens immediately, keeps a partial message when the user stops the stream, and only
persists completed answers server-side.

### 7.4 Graph projection and workspace status

- `GET /api/graph` projects document nodes and document-document edges from Postgres.
- `?include_entities=true` adds entity nodes and document-entity mention edges.
- The UI merges node positions across snapshots so refreshes do not reset the force simulation.
- Documents view filters low-weight links; knowledge view includes shared entities and all
  document/mention edges.
- Selecting a node opens the inspector; selecting an entity can open its mentioned documents.
- `GET /api/workspace/status` returns document count, chunk count, job counts and a revision derived
  from document and edge timestamps. Job heartbeats are intentionally excluded so the UI does not
  rebuild and reheat the graph every poll.

## 8. API surface

See `backend/app/api/schemas.py` for authoritative shapes. Key endpoint groups:

- Health/status: `GET /api/health`, `GET /api/workspace/status`.
- Documents: `GET /api/documents`, `GET /api/documents/{id}`,
  `GET /api/documents/{id}/file` (inline original-file view for local documents).
- Search: `POST /api/search`.
- Chat: `POST /api/chat`, `POST /api/chat/stream`, `GET/DELETE /api/chat/sessions/{id}`.
- Graph: `GET /api/graph`, `GET /api/graph/entities`.
- Memory: `GET /api/collections`, `GET /api/actions`, `GET /api/jobs`, `GET /api/events`.
- Ingestion: `POST /api/sources`, `GET /api/sources`, `PATCH/DELETE /api/sources/{id}`,
  `POST /api/sources/{id}/reconcile`, `POST /api/ingest`.
- Admin: reindex, rebuild edges, reconcile vectors, garbage-collect cache.

`POST /api/chat` returns `answer`, `citations[]` (doc/chunk/page/quote/offsets),
`related_documents[]` with `why_related` and evidence, `graph` (document + entity nodes with
highlight ids), `confidence`, `warnings`, `missing`.

API errors are typed and mapped centrally to HTTP responses with a message, code and optional
details. Local ingestion paths must resolve under `ALLOWED_ROOTS`.

## 9. Background jobs

Job kinds:

- `ingest_file`
- `delete_doc`
- `reindex_doc`
- `rebuild_edges`
- `rebuild_collections`
- `reconcile_source`
- `poll_source`
- `gc_cache`
- `reconcile_vectors`

Jobs have status, attempts, max attempts, priority, run-after time, lease and last error. Claiming
uses row locking with skip-locked semantics; failed jobs retry with backoff up to their attempt cap.
Duplicate jobs are deduplicated by job kind + dedupe key.

## 10. Configuration

Settings live in `app/settings.py` and read environment variables / `backend/.env`:

| Variable | Default | Notes |
| --- | --- | --- |
| `DATABASE_URL` | `postgresql+asyncpg://memoir:memoir@localhost:5432/memoir` | matches compose |
| `QDRANT_URL` | `http://localhost:6333` | |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | local only unless `ALLOW_REMOTE_OLLAMA=true` |
| `OLLAMA_CHAT_MODEL` | `ministral-3:3b` | 3.8B, Apache 2.0 |
| `OLLAMA_VLM_MODEL` | `qwen2.5vl:3b` | 3.75B vision |
| `DATA_DIR` | `backend/data` | allowed root for local ingest |
| `MAX_CONTEXT_TOKENS` | `5000` | evidence budget |
| `CORS_ORIGINS` | `http://localhost:5173` | comma separated |

Also relevant: 10 evidence chunks, 700 generated tokens, 120-second Ollama timeout, and 6 history
messages. `EMBEDDING_DIM` is validated against the loaded dense model at first use; a mismatch fails
fast.

## 11. Operations

- `python -m app.workers.main` runs the job loop and source supervisors; restart it after code changes.
- `uvicorn app.main:app --port 8000` runs the API.
- `alembic upgrade head` applies schema migrations.
- `GET /api/health` reports Postgres, Qdrant, Ollama and worker heartbeat status.
- `GET /api/jobs` and `GET /api/events` expose job state and pipeline events.
- Admin endpoints: `POST /api/admin/reindex`, `/api/admin/rebuild-edges`,
  `/api/admin/reconcile-vectors`, `/api/admin/gc-cache`.
- `scripts/seed_demo.py`, `scripts/eval.py` and `scripts/reindex.py` cover seeding, evaluation and
  full reindexing.

## 12. Failure and consistency properties

- Vectors for a new document version are written before the Postgres content commit.
- A failed ingest before commit preserves the previous searchable version.
- Stale vectors are deleted only after the new version commits.
- Qdrant hits are filtered against the current Postgres document version.
- Qdrant loss is recoverable from Postgres + files; graph/edge/collection data is rebuildable.
- Ollama failure returns 503 for chat while documents and graph reads still work.
- Qdrant failure returns 503 for chat/search but Postgres-backed reads remain available.
- Empty workspace returns an explicit grounded response without calling the LLM.
- No evidence returns an explicit gap statement and `missing` terms.
- Incomplete cloud scans never delete documents.
- Duplicate jobs are deduplicated by job kind + dedupe key.
- Uploaded/extracted media results are cached by content hash, model and prompt version.

## 13. Security and operational boundaries

- No authentication or multi-tenancy.
- Local ingestion paths must resolve under configured allowed roots.
- Cloud credentials and `.env` stay local and ignored by git.
- Proprietary LLM SDKs and API keys are rejected by the compliance script.
- Remote Ollama is disallowed unless explicitly enabled.
- Agent skills state, local data, model weights, build outputs and credentials are git-ignored.
- One API process and one worker process are expected in development; both are restart-safe.

## 14. Tests and evaluation

- `pytest -q` runs unit tests (chunker, ids, citations, confidence, actions, edges, entity
  resolution, prompt escaping).
- `pytest -q -m integration` runs real Postgres + Qdrant tests (ingest idempotency, update/delete,
  watcher, cloud resilience, graph, chat with a deterministic fake LLM).
- `python scripts/eval.py` runs the golden corpus (`tests/eval/`) through the live API and writes
  `tests/eval/report.json`: recall@5, MRR@10, citation validity, related recall, liaison coverage,
  groundedness, claim support, action recall/precision, collection assignment and latency.
- `python scripts/check_compliance.py` proves local <4B models and the absence of proprietary LLM
  clients, writing `COMPLIANCE.md`.

## 15. Deliberate limits

- Same bytes at two URIs are two documents (path-specific citations); moves preserve identity.
- No parent chunks: context expansion uses adjacent chunks (`chunk_index ± 1`).
- Video is out of scope; the watcher skips it.
- Text answers with citations are the scored path; TTS is not implemented.
