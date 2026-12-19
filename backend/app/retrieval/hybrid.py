"""Hybrid dense+sparse retrieval with Postgres hydration and version checks."""

from __future__ import annotations

import logging
from collections import defaultdict

from app.db.repositories import Repos
from app.domain.enums import RETRIEVABLE_STATUSES
from app.domain.models import ChunkHit, DocHit, QueryAnalysis
from app.ingestion.embeddings import ModelRuntime
from app.ingestion.indexer import ChunkIndex
from app.settings import Settings

log = logging.getLogger("memoir.retrieval")

RETRIEVABLE = {status.value for status in RETRIEVABLE_STATUSES}


async def retrieve(
    query: str,
    analysis: QueryAnalysis,
    *,
    repos: Repos,
    index: ChunkIndex,
    runtime: ModelRuntime,
    settings: Settings,
    top_k: int = 10,
    candidate_limit: int = 40,
) -> list[ChunkHit]:
    dense, sparse = await runtime.embed_query(query)
    raw = await index.query(
        dense,
        sparse,
        limit=max(candidate_limit, top_k * 4),
        modality=list(analysis.modalities) or None,
        source_ids=list(analysis.source_ids) or None,
    )
    hydrated = await repos.chunks.hydrate([hit.chunk_id for hit in raw])
    hits: list[ChunkHit] = []
    stale = 0
    for hit in raw:
        entry = hydrated.get(hit.chunk_id)
        if entry is None:
            continue
        chunk, doc = entry
        if hit.payload.get("doc_version") not in (None, doc.version):
            stale += 1
            continue
        if doc.status not in RETRIEVABLE:
            continue
        hits.append(
            ChunkHit(chunk=chunk, doc=doc, fusion_score=float(hit.score))
        )
    if stale:
        log.info("dropped %s stale vector hits", stale)
    return hits


async def retrieve_in_docs(
    query: str,
    doc_ids: list,
    *,
    repos: Repos,
    index: ChunkIndex,
    runtime: ModelRuntime,
    settings: Settings,
    limit: int = 3,
) -> list[ChunkHit]:
    if not doc_ids:
        return []
    dense, sparse = await runtime.embed_query(query)
    raw = await index.query_in_docs(dense, sparse, list(doc_ids), limit=limit)
    hydrated = await repos.chunks.hydrate([hit.chunk_id for hit in raw])
    hits: list[ChunkHit] = []
    for hit in raw:
        entry = hydrated.get(hit.chunk_id)
        if entry is None:
            continue
        chunk, doc = entry
        if hit.payload.get("doc_version") not in (None, doc.version):
            continue
        hits.append(ChunkHit(chunk=chunk, doc=doc, fusion_score=float(hit.score)))
    return hits


def group_by_doc(hits: list[ChunkHit], *, per_doc: int = 2) -> list[DocHit]:
    buckets: dict = defaultdict(list)
    for hit in hits:
        buckets[hit.doc.id].append(hit)
    docs: list[DocHit] = []
    for _doc_id, doc_hits in buckets.items():
        doc_hits.sort(key=lambda h: -h.score)
        best = doc_hits[0]
        docs.append(
            DocHit(
                doc=best.doc,
                score=best.score,
                chunks=tuple(h.chunk for h in doc_hits[:per_doc]),
            )
        )
    docs.sort(key=lambda d: -d.score)
    return docs


def section_bonus(hits: list[ChunkHit]) -> float:
    sections = {hit.chunk.section_path for hit in hits if hit.chunk.section_path}
    return 0.05 * min(len(sections), 3)


__all__ = ["RETRIEVABLE", "group_by_doc", "retrieve", "retrieve_in_docs", "section_bonus"]
