"""Qdrant index: named dense+sparse vectors, deterministic point IDs, RRF fusion."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from qdrant_client import AsyncQdrantClient, models

from app.settings import Settings, get_settings

log = logging.getLogger("memoir.index")

BATCH_SIZE = 64


@dataclass(frozen=True)
class ChunkPoint:
    chunk_id: uuid.UUID
    chunk_index: int
    dense: list[float]
    sparse: Any
    payload: dict


@dataclass(frozen=True)
class IndexHit:
    chunk_id: uuid.UUID
    score: float
    payload: dict
    dense_score: float = 0.0
    sparse_score: float = 0.0
    extra: dict = field(default_factory=dict)


def _sparse_vector(sparse: Any) -> models.SparseVector:
    if isinstance(sparse, models.SparseVector):
        return sparse
    indices = getattr(sparse, "indices", None)
    values = getattr(sparse, "values", None)
    if indices is None or values is None:
        raise TypeError(f"unsupported sparse embedding: {type(sparse)!r}")
    return models.SparseVector(
        indices=[int(i) for i in indices], values=[float(v) for v in values]
    )


class ChunkIndex:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.client = AsyncQdrantClient(
            url=self.settings.qdrant_url, api_key=self.settings.qdrant_api_key, timeout=30
        )
        self.collection = self.settings.chunk_collection
        self.centroids = self.settings.centroid_collection

    async def ping(self) -> bool:
        try:
            await self.client.get_collections()
            return True
        except Exception:
            return False

    async def ensure(self) -> None:
        existing = {c.name for c in (await self.client.get_collections()).collections}
        if self.collection not in existing:
            await self.client.create_collection(
                collection_name=self.collection,
                vectors_config={
                    "dense": models.VectorParams(
                        size=self.settings.embedding_dim, distance=models.Distance.COSINE
                    )
                },
                sparse_vectors_config={"sparse": models.SparseVectorParams(modifier=models.Modifier.IDF)},
                hnsw_config=models.HnswConfigDiff(m=16, ef_construct=100),
            )
            for field_name, schema in (
                ("doc_id", models.PayloadSchemaType.KEYWORD),
                ("chunk_id", models.PayloadSchemaType.KEYWORD),
                ("source_id", models.PayloadSchemaType.KEYWORD),
                ("modality", models.PayloadSchemaType.KEYWORD),
                ("mime_type", models.PayloadSchemaType.KEYWORD),
                ("doc_version", models.PayloadSchemaType.INTEGER),
                ("page_start", models.PayloadSchemaType.INTEGER),
            ):
                await self.client.create_payload_index(
                    collection_name=self.collection, field_name=field_name, field_schema=schema
                )
        if self.centroids not in existing:
            await self.client.create_collection(
                collection_name=self.centroids,
                vectors_config={
                    "dense": models.VectorParams(
                        size=self.settings.embedding_dim, distance=models.Distance.COSINE
                    )
                },
            )
            await self.client.create_payload_index(
                collection_name=self.centroids,
                field_name="doc_id",
                field_schema=models.PayloadSchemaType.KEYWORD,
            )

    async def delete_collections(self) -> None:
        for name in (self.collection, self.centroids):
            try:
                await self.client.delete_collection(name)
            except Exception:
                pass

    async def upsert_chunks(self, doc_id: uuid.UUID, version: int, points: list[ChunkPoint]) -> None:
        if not points:
            return
        for start in range(0, len(points), BATCH_SIZE):
            batch = points[start : start + BATCH_SIZE]
            await self.client.upsert(
                collection_name=self.collection,
                points=[
                    models.PointStruct(
                        id=str(point.chunk_id),
                        vector={"dense": point.dense, "sparse": _sparse_vector(point.sparse)},
                        payload={
                            **point.payload,
                            "doc_id": str(doc_id),
                            "chunk_id": str(point.chunk_id),
                            "chunk_index": point.chunk_index,
                            "doc_version": version,
                        },
                    )
                    for point in batch
                ],
                wait=True,
            )

    async def delete_stale(self, doc_id: uuid.UUID, keep_ids: list[uuid.UUID]) -> None:
        flt = models.Filter(
            must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=str(doc_id)))],
            must_not=[models.HasIdCondition(has_id=[str(i) for i in keep_ids])] if keep_ids else None,
        )
        await self.client.delete(
            collection_name=self.collection, points_selector=models.FilterSelector(filter=flt), wait=True
        )

    async def delete_doc(self, doc_id: uuid.UUID) -> None:
        flt = models.Filter(
            must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=str(doc_id)))]
        )
        await self.client.delete(
            collection_name=self.collection, points_selector=models.FilterSelector(filter=flt), wait=True
        )
        try:
            await self.client.delete(
                collection_name=self.centroids,
                points_selector=models.PointIdsList(points=[str(doc_id)]),
                wait=True,
            )
        except Exception:
            pass

    async def upsert_centroid(
        self, doc_id: uuid.UUID, version: int, vector: list[float], topics: list[str]
    ) -> None:
        await self.client.upsert(
            collection_name=self.centroids,
            points=[
                models.PointStruct(
                    id=str(doc_id),
                    vector={"dense": vector},
                    payload={"doc_id": str(doc_id), "doc_version": version, "topics": topics},
                )
            ],
            wait=True,
        )

    async def query(
        self,
        dense: list[float],
        sparse: Any,
        *,
        limit: int = 40,
        modality: list[str] | None = None,
        source_ids: list[uuid.UUID] | None = None,
    ) -> list[IndexHit]:
        query_filter = self._filter(modality=modality, source_ids=source_ids)
        result = await self.client.query_points(
            collection_name=self.collection,
            prefetch=[
                models.Prefetch(query=dense, using="dense", limit=max(limit, 40)),
                models.Prefetch(query=_sparse_vector(sparse), using="sparse", limit=max(limit, 40)),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            with_payload=True,
            query_filter=query_filter,
        )
        return [self._hit(point) for point in result.points]

    async def centroid_neighbors(
        self, doc_id: uuid.UUID, *, limit: int = 12
    ) -> list[tuple[uuid.UUID, float]]:
        points = await self.client.retrieve(
            collection_name=self.centroids, ids=[str(doc_id)], with_vectors=True, with_payload=True
        )
        if not points:
            return []
        vector = points[0].vector
        if isinstance(vector, dict):
            vector = vector.get("dense")
        if not vector:
            return []
        result = await self.client.query_points(
            collection_name=self.centroids,
            query=list(vector),
            using="dense",
            limit=limit + 1,
            with_payload=True,
        )
        out: list[tuple[uuid.UUID, float]] = []
        for point in result.points:
            if str(point.id) == str(doc_id):
                continue
            try:
                out.append((uuid.UUID(str(point.id)), float(point.score)))
            except ValueError:
                continue
        return out[:limit]

    async def query_in_docs(
        self, dense: list[float], sparse: Any, doc_ids: list[uuid.UUID], *, limit: int = 3
    ) -> list[IndexHit]:
        if not doc_ids:
            return []
        query_filter = models.Filter(
            must=[
                models.FieldCondition(
                    key="doc_id", match=models.MatchAny(any=[str(i) for i in doc_ids])
                )
            ]
        )
        result = await self.client.query_points(
            collection_name=self.collection,
            prefetch=[
                models.Prefetch(query=dense, using="dense", limit=max(limit * 4, 20)),
                models.Prefetch(query=_sparse_vector(sparse), using="sparse", limit=max(limit * 4, 20)),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=limit,
            with_payload=True,
            query_filter=query_filter,
        )
        return [self._hit(point) for point in result.points]

    async def scroll_doc(self, doc_id: uuid.UUID, *, page_size: int = 256) -> list[IndexHit]:
        flt = models.Filter(
            must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=str(doc_id)))]
        )
        hits: list[IndexHit] = []
        offset = None
        while True:
            points, offset = await self.client.scroll(
                collection_name=self.collection,
                scroll_filter=flt,
                limit=page_size,
                offset=offset,
                with_payload=True,
                with_vectors=False,
            )
            hits.extend(self._hit(point) for point in points)
            if offset is None:
                break
        return hits

    async def delete_points(self, point_ids: list[uuid.UUID]) -> None:
        if not point_ids:
            return
        await self.client.delete(
            collection_name=self.collection,
            points_selector=models.PointIdsList(points=[str(i) for i in point_ids]),
            wait=True,
        )

    async def all_doc_ids(self) -> set[uuid.UUID]:
        doc_ids: set[uuid.UUID] = set()
        offset = None
        while True:
            points, offset = await self.client.scroll(
                collection_name=self.collection,
                limit=512,
                offset=offset,
                with_payload=["doc_id"],
                with_vectors=False,
            )
            for point in points:
                raw = (point.payload or {}).get("doc_id")
                if raw:
                    try:
                        doc_ids.add(uuid.UUID(str(raw)))
                    except ValueError:
                        continue
            if offset is None:
                break
        return doc_ids

    async def count(self, doc_id: uuid.UUID | None = None) -> int:
        flt = None
        if doc_id is not None:
            flt = models.Filter(
                must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=str(doc_id)))]
            )
        result = await self.client.count(
            collection_name=self.collection, count_filter=flt, exact=True
        )
        return int(result.count)

    def _hit(self, point: Any) -> IndexHit:
        payload = dict(point.payload or {})
        return IndexHit(
            chunk_id=uuid.UUID(str(point.id)),
            score=float(getattr(point, "score", 0.0) or 0.0),
            payload=payload,
        )

    @staticmethod
    def _filter(
        *, modality: list[str] | None = None, source_ids: list[uuid.UUID] | None = None
    ) -> models.Filter | None:
        must = []
        if modality:
            must.append(models.FieldCondition(key="modality", match=models.MatchAny(any=list(modality))))
        if source_ids:
            must.append(
                models.FieldCondition(
                    key="source_id", match=models.MatchAny(any=[str(i) for i in source_ids])
                )
            )
        return models.Filter(must=must) if must else None


_index: ChunkIndex | None = None


async def get_index() -> ChunkIndex:
    global _index
    if _index is None:
        _index = ChunkIndex()
        await _index.ensure()
    return _index


def point_id(doc_id: uuid.UUID, chunk_index: int, content_hash: str) -> uuid.UUID:
    namespace = uuid.UUID("5f0f3f52-1c1f-4f9a-9e1e-2a5b7c9d0e11")
    return uuid.uuid5(namespace, f"{doc_id}:{chunk_index}:{content_hash}")


__all__ = ["ChunkIndex", "ChunkPoint", "IndexHit", "get_index", "point_id"]
