"""Cross-encoder reranking."""

from __future__ import annotations

import logging

from app.domain.models import ChunkHit
from app.ingestion.embeddings import ModelRuntime

log = logging.getLogger("memoir.rerank")


async def rerank(
    query: str, hits: list[ChunkHit], *, runtime: ModelRuntime, top_n: int = 20
) -> list[ChunkHit]:
    if not hits:
        return []
    try:
        scores = await runtime.rerank(query, [hit.chunk.embed_text for hit in hits])
    except Exception as exc:
        log.warning("rerank failed, keeping fusion order: %s", exc)
        return hits[:top_n]
    if len(scores) != len(hits):
        log.warning("rerank produced %s scores for %s hits", len(scores), len(hits))
        return hits[:top_n]
    rescored = [hit.with_rerank(score) for hit, score in zip(hits, scores, strict=False)]
    rescored.sort(key=lambda hit: -(hit.rerank_score or 0.0))
    return rescored[:top_n]


def sigmoid(score: float) -> float:
    try:
        return 1.0 / (1.0 + 2.718281828459045 ** (-score))
    except OverflowError:
        return 0.0 if score < 0 else 1.0


__all__ = ["rerank", "sigmoid"]
