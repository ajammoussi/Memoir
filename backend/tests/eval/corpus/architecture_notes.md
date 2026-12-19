# Workspace memory architecture notes

## Services

The system runs one API process and one worker process. Postgres is the system of record for
documents, chunks, entities, relations, document edges, jobs and chat history. Qdrant stores only
vectors. The worker owns ingestion, knowledge-graph enrichment and edge rebuilds.

## Ingestion

Local folders are watched with watchfiles. Cloud folders are polled every 60 seconds. A
document is parsed, chunked and embedded before the Postgres transaction commits, so a failed
ingest never replaces the previous version. See [onboarding guide](onboarding_guide.md) for the
local setup steps.

## Retrieval

Dense and sparse retrieval are fused with reciprocal rank fusion, then reranked with a small
cross-encoder. Personalized PageRank expands the seed documents along typed document edges.
Answers must cite chunk-level evidence.

## Risks

- Embedding model changes require a versioned collection.
- The worker and API must share the same Qdrant collection version.
