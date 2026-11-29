# Memoir architecture

Memoir is a grounded workspace memory: it watches folders and cloud links, normalizes every
format into one evidence contract, stores the knowledge graph in Postgres, retrieves with dense +
sparse fusion and a cross-encoder, and answers only from retrieved evidence with citations and
explicit relation briefs.

This document describes the target architecture. It supersedes the old `REFACTOR_PLAN.md`.

## 1. Principles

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

## 2. Runtime

```mermaid
flowchart LR
  UI[React constellation UI] --> API[FastAPI]
  API --> QG[LangGraph query workflow]
  QG --> PG[(Postgres)]
  QG --> QD[(Qdrant)]
  QG --> LLM[Ollama chat]
  W[Worker] --> JOBS[(jobs table)]
  JOBS --> ING[ingestion]
  ING --> EX[extractors]
  ING --> QD
  ING --> KG[knowledge graph]
  KG --> PG
  W --> SRC[local watcher + cloud pollers]
  SRC --> JOBS
```

| Process | Responsibility |
| --- | --- |
| `api` | HTTP, query workflow, graph reads. Stateless. |
| `worker` | source supervisors, durable job loop, ingestion, KG enrichment, edge/collection rebuilds |
| `postgres` | system of record, queue, chat history, cache |
| `qdrant` | dense + sparse vector index (named vectors, RRF at query time) |
| `ollama` | local chat and vision models |

`docker compose up -d` starts Postgres and Qdrant. Ollama runs on the host. API and worker are
local processes in development.

## 3. Module layout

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

## 4. Data model

Postgres tables: `sources`, `documents`, `chunks`, `entities`, `entity_aliases`, `mentions`,
`doc_entities`, `relations`, `doc_edges`, `collections`, `collection_members`, `document_actions`,
`jobs`, `chat_sessions`, `chat_messages`, `cache_entries`, `pipeline_events`, `worker_heartbeats`.

Invariants:

- `documents.version` increments only on a successful replace.
- `chunks.id = uuid5(NS, f"{doc_id}:{chunk_index}:{content_hash}")`, and the Qdrant point id is the
  chunk id. Re-ingesting unchanged content produces identical ids.
- Qdrant payloads carry `doc_id`, `chunk_id`, `doc_version`, `source_id`, `modality`, `mime_type`,
  `page_start`, `page_end`, `section_path`, `content_hash` — never chunk text.
- Retrieval hydrates chunk text from Postgres and drops vectors whose `doc_version` differs from
  `documents.version`.
- `doc_edges` stores one canonical row per pair and kind with `src_doc_id < dst_doc_id`.
- Only `ready` and `partial` documents are retrievable and displayed.

### Qdrant collections

- `memoir__bge_small_en_v1_5__v1__chunks`: named `dense` (384-d cosine) + `sparse` (BM25/IDF).
- `memoir__bge_small_en_v1_5__v1__centroids`: one point per document, used only for semantic
  document edges.

Collection names are versioned by embedding model and version, so a model change never mixes
vector spaces.

## 5. Ingestion

```
watch/poll -> jobs(ingest_file) -> extract -> chunk -> enrich -> embed
           -> Qdrant upsert (version+1)
           -> Postgres transaction: replace chunks, bump version, enqueue rebuild_edges
           -> delete stale vectors -> centroids -> KG enrichment
```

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

Update/delete semantics:

| Event | Detection | Action |
| --- | --- | --- |
| new | `(source, uri)` absent | insert `pending`, enqueue ingest |
| modified | raw hash differs | two-phase replace, version+1, re-embed |
| touch only | hash equal | update mtime, no re-embed |
| moved | same hash, new URI | update URI in place, keep chunks/vectors |
| deleted | missing after a complete scan | `status=deleted`, delete vectors/graph rows |
| cloud transient | 429/5xx/timeout | scan `complete=False`, no deletion |

## 6. Knowledge graph

- **Entities**: GLiNER zero-shot NER (person/organization/project/product/technology/concept/…)
  plus high-precision regex for metrics, documents and dates-as-attributes.
- **Resolution**: exact alias → exact name → type-constrained trigram + rapidfuzz. ≥88 merges, 72–88
  creates a new entity plus a `candidate` alias, different types never merge. Fuzzy matches never
  enter the exact alias table.
- **Relations**: Ollama structured output plus rules, validated against the chunk text, cached by
  chunk hash + model + prompt version, capped per chunk.
- **Document edges**: `semantic` (centroid cosine), `topic_overlap` and `entity_overlap`
  (IDF-weighted Jaccard), `explicit_link` (markdown/wikilinks), `same_source` (same folder). Top 8
  per document per kind with a deterministic tie-break; no all-pairs edges.
- **Themes**: Louvain communities over the document graph, labelled from member topics/entities and
  stored in `collections`/`collection_members`.
- **Actions**: LLM extraction with evidence-quote validation and a rule fallback; deduped by
  `sha256(normalized text)`; capped at 10 per document.

Postgres is chosen over Neo4j because the graph must join to citations transactionally and the
workload is 1–2 hop evidence-linked expansion on a single laptop. If the product later needs
arbitrary-depth analytics or >50k documents, project these tables into a read-only Neo4j via an
outbox; never dual-write inside the ingest transaction.

## 7. Query and answer

`retrieval/query_graph.py` is a LangGraph state machine, compiled per request:

```
analyze -> retrieve(+rerank) -> expand(PPR) -> pack -> synthesize -> verify
verify --(coverage/claims/related below gate and attempt < 2)--> synthesize
verify --> finalize -> END
```

No LLM routing. Nodes are deterministic Python; the conditional is code.

1. **Analyze**: Ollama structured output for intent/entities/keywords/hop budget, cached 1 hour,
   deterministic fallback.
2. **Retrieve**: dense + sparse prefetch with RRF, hydrate from Postgres, cross-encoder rerank.
3. **Expand**: seeds = top docs + entity anchors; bounded subgraph; personalized PageRank; top 5
   related documents with two evidence chunks each.
4. **Pack**: max 10 evidence chunks, max 5 related briefs, max 10 actions for action intent,
   token budget 5000, history trimmed to start at a user turn. Theme/list questions also get a
   `<collections>` block (label, size, summary) as organizational metadata; action items are mapped
   to the `[S#]` evidence chunk that backs their quote.
5. **Synthesize**: system prompt forbids outside knowledge, requires `[S#]` per factual sentence and
   demands explicit liaison statements for related documents. Evidence is a fenced user block,
   escaped, never a system message.
6. **Verify**: citation validation (grouped `[S1, S2]` tags normalized, unknown tags removed),
   claim support (lexical overlap plus value-normalized numbers, so `$2.9M` matches `$2.9 million`),
   related-document coverage, and a lead-in check that rejects "… are as follows:" style answers.
   One bounded retry with stricter instructions, then deterministic paragraphs for any related
   document or action item the answer omitted.
7. **Confidence**: `0.40*retrieval + 0.20*coverage + 0.15*graph + 0.15*verification + 0.10*analysis`
   with all components returned.

Failure modes: Ollama down → `503` with a retrieval-only hint; Qdrant down → `503` for chat/search,
documents/graph still served from Postgres; empty workspace → explicit 200 answer with zero
confidence; no evidence → explicit gap statement and `missing` terms.

## 8. API

See `backend/app/api/schemas.py` for the authoritative shapes. Highlights:

- `GET /api/workspace/status` returns a `revision` string the UI polls every 3 seconds.
- `POST /api/chat` returns `answer`, `citations[]` (doc/chunk/page/quote/offsets),
  `related_documents[]` with `why_related` and evidence, `graph` (document + entity nodes with
  highlight ids), `confidence`, `warnings`, `missing`.
- `POST /api/search` returns hits + related + graph without synthesis.
- `GET /api/graph` returns the document constellation; `GET /api/graph/entities` returns the entity
  graph.
- `GET /api/actions`, `GET /api/collections`, `GET /api/documents/{id}` expose structured memory.
- `POST /api/sources`, `DELETE /api/sources/{id}`, `POST /api/sources/{id}/reconcile`,
  `POST /api/ingest` manage ingestion; local paths must resolve under `ALLOWED_ROOTS`.

## 9. Configuration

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

`EMBEDDING_DIM` is validated against the loaded dense model at first use; a mismatch fails fast.

## 10. Operations

- `python -m app.workers.main` runs the job loop and source supervisors (restart after code changes).
- `uvicorn app.main:app --port 8000` runs the API.
- `GET /api/health` reports Postgres, Qdrant, Ollama and worker heartbeat.
- `GET /api/jobs`, `GET /api/events` expose job state and pipeline events.
- Admin endpoints: `POST /api/admin/reindex`, `/api/admin/rebuild-edges`,
  `/api/admin/reconcile-vectors`, `/api/admin/gc-cache`.

## 11. Tests and evaluation

- `pytest -q` runs unit tests (chunker, ids, citations, confidence, actions, edges, entity
  resolution, prompt escaping).
- `pytest -q -m integration` runs real Postgres + Qdrant tests (ingest idempotency, update/delete,
  watcher, cloud resilience, graph, chat with a deterministic fake LLM).
- `python scripts/eval.py` runs the golden corpus (`tests/eval/`) through the live API and writes
  `tests/eval/report.json`: recall@5, MRR@10, citation validity, related recall, liaison coverage,
  groundedness, claim support, action recall/precision, collection assignment and latency.
- `python scripts/check_compliance.py` proves local <4B models and the absence of proprietary LLM
  clients, writing `COMPLIANCE.md`.

## 12. Deliberate limits

- One workspace per deployment; no auth or multi-tenancy.
- Same bytes at two URIs are two documents (path-specific citations); moves preserve identity.
- No parent chunks: context expansion uses adjacent chunks (`chunk_index ± 1`).
- Video is out of scope; the watcher skips it.
- Text answers with citations are the scored path; TTS is not implemented.
