# Memoir — Project Architecture Summary

## 1. Purpose and scope

Memoir is a local-first, grounded workspace memory system. It watches local folders and public
cloud links, ingests heterogeneous files, builds a knowledge graph in Postgres, and answers
questions only from retrieved evidence. Every answer carries citations to document chunks and can
include related-document explanations, confidence, warnings and missing-evidence terms.

One workspace per deployment. No authentication or multi-tenancy. Video is out of scope.

## 2. System context

External actors and systems:

- **User** using a desktop web browser.
- **Local filesystem** folders registered as watched sources.
- **Google Drive / OneDrive** shared folders accessed through provider APIs (optional).
- **Ollama** running on the host for local chat, structured extraction and vision captions.
- **Docker Compose** running PostgreSQL and Qdrant.
- **API process**, **worker process** and **React UI** running natively in development.

No proprietary LLM APIs are used. Chat and vision models are local and under 4B parameters.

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
Qdrant collections.

The Docker Compose deployment contains only Postgres and Qdrant. Ollama runs on the host. The API,
worker and UI are started separately.

## 4. Component responsibilities

### 4.1 React UI

- TypeScript + React 19 + Vite 7 single-page application.
- Three-column desktop workspace: document/theme/action library, knowledge-graph canvas, and a
  full-height document/entity inspector. A top-bar Chat button opens a collapsible streamed-chat
  panel above the inspector when requested.
- Fetches documents, collections, actions, workspace status, health and graph snapshots from the
  API.
- Polls `/api/workspace/status` every 3 seconds and `/api/health` every 15 seconds.
- Renders document and entity graph nodes with a custom `react-force-graph-2d` canvas.
- Opens document details from the graph, library, search, citations and action items.
- Streams chat over SSE and renders citations, confidence, warnings, related documents and graph
  highlights.
- Uses a local detail cache with loading/refreshing states so zero-count placeholders are not shown
  before a document detail request completes.

### 4.2 FastAPI API

- Stateless HTTP interface under `/api`.
- Route groups: health/workspace status, documents, search, chat and SSE chat, graph, entities,
  collections, actions, sources, ingest, jobs, events, admin.
- Maps request-level dependencies: repositories, Qdrant index, Ollama client, embedding runtime and
  settings.
- Runs the LangGraph retrieval/answer workflow for chat and search.
- Reads graph projections, document details, themes and action items from Postgres.
- Serves SSE frames for streamed chat.
- Enqueues ingestion/admin jobs in Postgres; does not execute ingestion itself.
- Serves documents/graph from Postgres even when Ollama or Qdrant is unavailable.

### 4.3 Worker

- Long-running durable job loop.
- Runs source supervisors for local watchers and cloud pollers.
- Claims queued jobs from Postgres with leases and dispatches them to job handlers.
- Handles ingestion, reindex, delete, source reconcile, vector reconciliation, cache cleanup,
  edge rebuilds and collection rebuilds.
- Executes the ingestion pipeline and post-ingest knowledge-graph enrichment.
- Writes pipeline events and worker heartbeats.

### 4.4 Postgres repositories

All database access is grouped into repositories bundled by `Repos.from_session(session)`. The API
uses request-scoped sessions; the worker opens its own session/transaction per job step.

### 4.5 Qdrant index

Stores vectors and identifiers only. Chunk text, offsets and provenance are hydrated from Postgres.
Collection names are versioned by embedding model and embedding version.

## 5. Data ownership and stores

### 5.1 Postgres — system of record

Stores:

- sources
- documents
- chunks
- entities and aliases
- mentions
- relations
- document edges
- themes/collections and collection membership
- action items
- jobs
- chat sessions and messages
- cache entries
- pipeline events
- worker heartbeats

Postgres owns the graph semantics. Qdrant is derived and rebuildable.

### 5.2 Qdrant — vector index

Two logical collections per embedding configuration:

- chunk collection: named dense vector + named sparse vector, one point per chunk;
- centroid collection: one point per document, used for semantic document edges.

Qdrant payload contains ids and metadata such as document id, chunk id, document version, source id,
modality, MIME type, page range, section path, content hash and embedding model/version. It does not
contain chunk text.

Retrieval hydrates text from Postgres and drops vector hits whose payload document version differs
from the current document version.

### 5.3 Local filesystem and cloud providers

Local folders are watched by the worker. Cloud sources are polled. Provider files are downloaded
into a local cache before ingestion. Incomplete cloud scans never imply deletion.

### 5.4 Ollama

Used for:

- query intent/entity/keyword analysis;
- document summaries;
- relation extraction;
- action-item extraction;
- answer synthesis;
- optional vision captions.

Dense embeddings, sparse BM25 vectors and the reranker run through local FastEmbed models.

## 6. Core domain model

- **Source**: a local folder, Google Drive folder, OneDrive folder or upload.
- **Document**: one indexed file with path, modality, content hash, parser version, embedding
  version, status, summary, topics, chunk count and version.
- **Chunk**: evidence unit with text, contextual embedding text, token count, character offsets,
  page range and section path. Chunk ids are deterministic UUIDv5 values derived from document id,
  chunk index and content hash.
- **Entity**: typed named entity plus aliases.
- **Mention**: entity surface form located in a chunk with offsets and confidence.
- **Relation**: subject/predicate/object with document, chunk, offsets, extractor and confidence.
- **Document edge**: typed relationship between two documents with weight and provenance.
- **Collection/theme**: a Louvain community over document edges with label, summary and member
  documents.
- **Action item**: structured task/deadline/decision/follow-up/commitment with evidence quote,
  optional due date/owner and status.
- **Job**: durable queued/running/succeeded/failed/cancelled work item.
- **Chat message**: user or assistant message with citations, related documents, graph snapshot,
  confidence and warnings.

Document statuses: `pending`, `processing`, `ready`, `partial`, `failed`, `deleted`. Only `ready`
and `partial` documents are retrievable and displayed.

## 7. End-to-end flows

### 7.1 Source registration and scanning

1. User registers a local path or cloud link through the UI or API.
2. API validates local paths against allowed roots and upserts a source.
3. API enqueues a source reconcile or poll job.
4. Worker supervisor scans the source and compares files to existing documents by source + URI and
   content hash.
5. New/modified files get ingest jobs; unchanged files are left alone; moves preserve document
   identity; files missing after a complete scan are deleted; transient cloud failures suppress
   deletion.

### 7.2 File ingestion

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

Failure before the Postgres commit leaves the previous document version searchable. The ingestion
order is a core consistency invariant.

### 7.3 Knowledge-graph enrichment

1. Extract entities/mentions from chunks.
2. Resolve aliases and fuzzy matches into existing or new entities.
3. Extract typed relations from chunks.
4. Replace document entity/mention/relation rows.
5. Extract action items and validate evidence quotes.
6. Recompute entity counts.
7. Mark the document version as enriched.

Document edges are rebuilt separately from:

- semantic centroid similarity;
- topic overlap (IDF-weighted Jaccard);
- entity overlap (IDF-weighted Jaccard);
- explicit markdown/wikilinks;
- same-source membership.

Edges are capped per document/kind with deterministic tie-breaking. Collections are Louvain
communities over the document graph.

### 7.4 Search

`POST /api/search`:

1. Analyze the query.
2. Dense + sparse retrieval with reciprocal-rank fusion.
3. Hydrate chunks from Postgres and discard stale document versions.
4. Cross-encoder rerank.
5. Expand related documents with a bounded personalized-PageRank traversal over document edges.
6. Return hits, related documents and a graph snapshot.

No LLM answer synthesis occurs on the search path.

### 7.5 Chat and answer generation

`POST /api/chat` or `POST /api/chat/stream` runs a LangGraph state machine:

1. **Analyze** query intent, entities, keywords, modalities and hop budget.
2. **Retrieve** hybrid dense/sparse candidates, hydrate, rerank.
3. **Expand** from top documents and entity anchors through document edges using personalized
   PageRank.
4. **Pack** evidence: up to 10 chunks, up to 5 related briefs, actions for action intent, theme
   metadata for theme/list questions, bounded token budget and trimmed history.
5. **Synthesize** a prose answer using only the evidence block; every factual sentence must carry a
   `[S#]` citation.
6. **Verify** citations, claim support, related-document coverage and degenerate lead-ins.
7. Optionally retry once with stricter instructions.
8. **Finalize** by removing unknown citations, adding deterministic paragraphs for omitted related
   documents/actions, computing warnings, missing terms and confidence.

Confidence is composed from retrieval, citation coverage, graph support, verification and query
analysis components.

The answer is persisted with citations, related documents, graph snapshot, confidence and warnings.
The UI receives the same structure.

### 7.6 Streaming chat

`POST /api/chat/stream` returns `text/event-stream` frames:

- `stage`: `searching` or `writing`;
- `token`: incremental answer text;
- `reset`: clear partial text before a verifier retry;
- `done`: full chat response;
- `error`: code and message.

The UI appends tokens immediately, keeps a partial message when the user stops the stream, and only
persists completed answers server-side.

### 7.7 Graph projection and inspection

- `GET /api/graph` projects document nodes and document-document edges from Postgres.
- `?include_entities=true` adds entity nodes and document-entity mention edges.
- The UI merges node positions across snapshots so refreshes do not reset the force simulation.
- Documents view filters low-weight links; knowledge view includes shared entities and all
  document/mention edges.
- Selecting a node opens the inspector; selecting an entity can open its mentioned documents.
- The inspector loads document detail asynchronously and refreshes when workspace or graph revisions
  change.

### 7.8 Workspace status polling

`GET /api/workspace/status` returns document count, chunk count, job counts and a revision derived
from document and edge timestamps. Job heartbeats are intentionally excluded from the revision so
the UI does not rebuild and reheat the graph every poll.

## 8. API surface

Key endpoint groups:

- Health/status: `GET /api/health`, `GET /api/workspace/status`.
- Documents: `GET /api/documents`, `GET /api/documents/{id}`, `GET /api/documents/{id}/file`
  (inline original-file view for local documents).
- Search: `POST /api/search`.
- Chat: `POST /api/chat`, `POST /api/chat/stream`, `GET/DELETE /api/chat/sessions/{id}`.
- Graph: `GET /api/graph`, `GET /api/graph/entities`.
- Memory: `GET /api/collections`, `GET /api/actions`, `GET /api/jobs`, `GET /api/events`.
- Ingestion: `POST /api/sources`, `GET /api/sources`, `PATCH/DELETE /api/sources/{id}`,
  `POST /api/sources/{id}/reconcile`, `POST /api/ingest`.
- Admin: reindex, rebuild edges, reconcile vectors, garbage-collect cache.

API errors are typed and mapped centrally to HTTP responses with a message, code and optional
details.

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

## 10. Configuration and models

Runtime configuration is read by the API and worker from environment variables and
`backend/.env`.

Representative values:

- Postgres: `postgresql+asyncpg://memoir:memoir@localhost:5432/memoir`
- Qdrant: `http://localhost:6333`
- Ollama: `http://localhost:11434`
- Chat model: `ministral-3:3b`
- Vision model: `qwen2.5vl:3b`
- Dense embedding: `BAAI/bge-small-en-v1.5`
- Sparse: `Qdrant/bm25`
- Reranker: `Xenova/ms-marco-MiniLM-L-6-v2`
- CORS origin: `http://localhost:5173`
- Data root/allowed roots: `backend/data`
- Evidence/chunk/context limits: 10 chunks, 5000 context tokens
- Chat cap: 700 generated tokens
- Ollama timeout: 120 seconds
- History: 6 messages

Postgres remains the source of truth even when derived indexes are being rebuilt.

## 11. Failure and consistency properties

- Vectors for a new document version are written before the Postgres content commit.
- A failed ingest before commit preserves the previous searchable version.
- Stale vectors are deleted only after the new version commits.
- Qdrant hits are filtered against the current Postgres document version.
- Qdrant loss is recoverable from Postgres + files; graph/edge/collection data is rebuildable.
- Ollama failure returns 503 for chat while documents and graph reads still work.
- Qdrant failure returns 503 for chat/search but Postgres-backed reads remain available.
- Empty workspace returns an explicit grounded response without calling the LLM.
- Incomplete cloud scans never delete documents.
- Duplicate jobs are deduplicated by job kind + dedupe key.
- Uploaded/extracted media results are cached by content hash, model and prompt version.

## 12. Security and operational boundaries

- No authentication or multi-tenancy.
- Local ingestion paths must resolve under configured allowed roots.
- Cloud credentials and `.env` stay local and ignored by git.
- Proprietary LLM SDKs and API keys are rejected by the compliance script.
- Remote Ollama is disallowed unless explicitly enabled.
- Agent skills state, local data, model weights, build outputs and credentials are git-ignored.
- One API process and one worker process are expected in development; both are restart-safe.

## 13. Testing, evaluation and operations

- Unit tests cover chunking, point ids, citations, confidence, actions, edges, entity resolution,
  sanitization and prompt escaping.
- Integration tests use real Postgres/Qdrant/FastEmbed for ingestion idempotency, version replacement,
  deletion, watcher paths, cloud resilience, graph/entity enrichment, chat/history, SSE and graph API.
- The golden evaluation harness scores recall@5, MRR@10, citation validity, related recall, liaison
  coverage, groundedness, claim support, action recall/precision, collection assignment and latency
  against a stored baseline.
- Compliance checks local model size and absence of proprietary LLM clients.
- Operational commands: run API, run worker, run Alembic migrations, seed demo data, reindex,
  rebuild edges, reconcile vectors, GC cache.
- Health reports Postgres, Qdrant, Ollama and worker heartbeat status.
