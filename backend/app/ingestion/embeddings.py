"""CPU model runtime: dense, sparse, reranker (one serialized inference at a time)."""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any

from app.settings import Settings, get_settings

log = logging.getLogger("memoir.embeddings")


class ModelRuntime:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._dense = None
        self._sparse = None
        self._reranker = None
        self._lock = asyncio.Semaphore(1)
        self._dim_checked = False

    # ── lazy model loading ─────────────────────────────────────
    def _dense_model(self):
        if self._dense is None:
            from fastembed import TextEmbedding

            os.environ.setdefault("FASTEMBED_THREADS", str(self.settings.fastembed_threads))
            log.info("loading dense model %s", self.settings.embedding_model)
            self._dense = TextEmbedding(model_name=self.settings.embedding_model, threads=self.settings.fastembed_threads)
        return self._dense

    def _sparse_model(self):
        if self._sparse is None:
            from fastembed import SparseTextEmbedding

            log.info("loading sparse model %s", self.settings.sparse_model)
            self._sparse = SparseTextEmbedding(
                model_name=self.settings.sparse_model, threads=self.settings.fastembed_threads
            )
        return self._sparse

    def _reranker_model(self):
        if self._reranker is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            log.info("loading reranker %s", self.settings.rerank_model)
            self._reranker = TextCrossEncoder(model_name=self.settings.rerank_model)
        return self._reranker

    # ── sync bodies (run in a worker thread) ───────────────────
    def _dense_passages_sync(self, texts: list[str]) -> list[list[float]]:
        model = self._dense_model()
        embed = getattr(model, "passage_embed", None) or model.embed
        return [list(map(float, vector)) for vector in embed(texts)]

    def _dense_query_sync(self, text: str) -> list[float]:
        model = self._dense_model()
        embed = getattr(model, "query_embed", None) or model.embed
        vectors = [list(map(float, vector)) for vector in embed([text])]
        if not vectors:
            raise RuntimeError("dense encoder returned no vector")
        return vectors[0]

    def _sparse_sync(self, texts: list[str]) -> list[Any]:
        model = self._sparse_model()
        return list(model.embed(texts))

    def _rerank_sync(self, query: str, documents: list[str]) -> list[float]:
        model = self._reranker_model()
        scores = model.rerank(query, documents)
        return [float(score) for score in scores]

    # ── async API ──────────────────────────────────────────────
    async def embed_documents(self, texts: list[str]) -> tuple[list[list[float]], list[Any]]:
        if not texts:
            return [], []
        async with self._lock:
            dense, sparse = await asyncio.gather(
                asyncio.to_thread(self._dense_passages_sync, list(texts)),
                asyncio.to_thread(self._sparse_sync, list(texts)),
            )
        if not self._dim_checked:
            dim = len(dense[0])
            if dim != self.settings.embedding_dim:
                raise RuntimeError(
                    f"Embedding dimension mismatch: model {self.settings.embedding_model} produced {dim}, "
                    f"settings.embedding_dim={self.settings.embedding_dim}"
                )
            self._dim_checked = True
        return dense, sparse

    async def embed_query(self, text: str) -> tuple[list[float], Any]:
        async with self._lock:
            dense, sparse = await asyncio.gather(
                asyncio.to_thread(self._dense_query_sync, text),
                asyncio.to_thread(self._sparse_sync, [text]),
            )
        if not sparse:
            raise RuntimeError("sparse encoder returned no vector")
        return dense, sparse[0]

    async def rerank(self, query: str, documents: list[str]) -> list[float]:
        if not documents:
            return []
        async with self._lock:
            return await asyncio.to_thread(self._rerank_sync, query, list(documents))

    async def warmup(self) -> int:
        dense, _ = await self.embed_documents(["warmup"])
        return len(dense[0])


_runtime: ModelRuntime | None = None


async def get_runtime() -> ModelRuntime:
    global _runtime
    if _runtime is None:
        _runtime = ModelRuntime()
    return _runtime


__all__ = ["ModelRuntime", "get_runtime"]
