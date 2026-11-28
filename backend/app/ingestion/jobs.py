"""Job handlers: one function per job kind, all idempotent."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.domain.enums import DocStatus, JobKind
from app.domain.errors import DocumentMissing
from app.domain.models import JobRecord
from app.ingestion.indexer import ChunkIndex, get_index
from app.ingestion.pipeline import IngestionPipeline
from app.settings import Settings, get_settings

log = logging.getLogger("memoir.jobs")


class JobHandlers:
    def __init__(
        self,
        *,
        settings: Settings | None = None,
        index: ChunkIndex | None = None,
        pipeline: IngestionPipeline | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._index = index
        self.pipeline = pipeline

    async def _get_index(self) -> ChunkIndex:
        return self._index or await get_index()

    async def _get_pipeline(self) -> IngestionPipeline:
        if self.pipeline is None:
            from app.kg.service import on_document_ready

            self.pipeline = IngestionPipeline(settings=self.settings, on_ready=on_document_ready)
        return self.pipeline

    async def handle(self, job: JobRecord) -> None:
        handler = {
            JobKind.INGEST_FILE: self.ingest_file,
            JobKind.DELETE_DOC: self.delete_doc,
            JobKind.REINDEX_DOC: self.reindex_doc,
            JobKind.REBUILD_EDGES: self.rebuild_edges,
            JobKind.REBUILD_COLLECTIONS: self.rebuild_collections,
            JobKind.RECONCILE_SOURCE: self.reconcile_source,
            JobKind.POLL_SOURCE: self.poll_source,
            JobKind.RECONCILE_VECTORS: self.reconcile_vectors,
            JobKind.GC_CACHE: self.gc_cache,
        }.get(job.kind)
        if handler is None:
            raise ValueError(f"unknown job kind: {job.kind}")
        await handler(job)

    # ── ingestion ──────────────────────────────────────────────
    async def ingest_file(self, job: JobRecord) -> None:
        doc_id = uuid.UUID(job.payload["doc_id"])
        local_path = job.payload.get("local_path")
        pipeline = await self._get_pipeline()
        try:
            result = await pipeline.ingest_document(
                doc_id,
                local_path=Path(local_path) if local_path else None,
                force=bool(job.payload.get("force")),
            )
        except DocumentMissing:
            log.info("skipping ingest for missing document %s", doc_id)
            return
        log.info(
            "ingest doc=%s status=%s version=%s chunks=%s unchanged=%s",
            doc_id,
            result.status,
            result.version,
            result.chunk_count,
            result.unchanged,
        )

    async def delete_doc(self, job: JobRecord) -> None:
        doc_id = uuid.UUID(job.payload["doc_id"])
        index = await self._get_index()
        async with SessionFactory() as session:
            repos = Repos.from_session(session)
            edges = await repos.graph.incident_edges([doc_id])
            neighbor_ids = {edge.other(doc_id) for edge in edges}
        await index.delete_doc(doc_id)
        async with SessionFactory() as session:
            async with session.begin():
                repos = Repos.from_session(session)
                await repos.documents.purge_for_delete(doc_id)
                doc = await repos.documents.get(doc_id, include_deleted=True)
                if doc is not None:
                    source = await repos.sources.get(doc.source_id)
                    if source is not None and not source.enabled:
                        remaining = await repos.documents.list_ids_for_source(source.id)
                        if not remaining:
                            await repos.sources.delete(source.id)
                if neighbor_ids:
                    await repos.jobs.enqueue(
                        JobKind.REBUILD_EDGES, {"doc_ids": [str(i) for i in neighbor_ids]}, dedupe_key="edges:neighbors"
                    )
                await repos.events.log("info", "doc.deleted", doc_id=doc_id)

    async def reindex_doc(self, job: JobRecord) -> None:
        doc_id = uuid.UUID(job.payload["doc_id"])
        pipeline = await self._get_pipeline()
        await pipeline.ingest_document(doc_id, force=True)

    # ── derived jobs ───────────────────────────────────────────
    async def rebuild_edges(self, job: JobRecord) -> None:
        from app.kg.edges import rebuild_all_edges, rebuild_doc_edges

        async with SessionFactory() as session:
            repos = Repos.from_session(session)
            if job.payload.get("all"):
                doc_ids = None
            else:
                doc_ids = [uuid.UUID(str(d)) for d in job.payload.get("doc_ids", [])]
                if not doc_ids and job.payload.get("doc_id"):
                    doc_ids = [uuid.UUID(job.payload["doc_id"])]
            if doc_ids is None:
                await rebuild_all_edges(repos, self.settings)
            else:
                for doc_id in doc_ids:
                    await rebuild_doc_edges(repos, doc_id, self.settings)
            await repos.jobs.enqueue(
                JobKind.REBUILD_COLLECTIONS, {}, dedupe_key="collections", priority=-1
            )
            await session.commit()

    async def rebuild_collections(self, job: JobRecord) -> None:
        from app.kg.collections import rebuild_collections

        async with SessionFactory() as session:
            repos = Repos.from_session(session)
            await rebuild_collections(repos, self.settings)
            await session.commit()

    # ── sources ────────────────────────────────────────────────
    async def reconcile_source(self, job: JobRecord) -> None:
        from app.sources.reconcile import reconcile_source

        source_id = uuid.UUID(job.payload["source_id"])
        await reconcile_source(source_id, settings=self.settings)

    async def poll_source(self, job: JobRecord) -> None:
        from app.sources.cloud.poller import poll_source

        source_id = uuid.UUID(job.payload["source_id"])
        await poll_source(source_id, settings=self.settings)

    # ── maintenance ────────────────────────────────────────────
    async def reconcile_vectors(self, job: JobRecord) -> None:
        index = await self._get_index()
        async with SessionFactory() as session:
            repos = Repos.from_session(session)
            docs = await repos.documents.list_documents(
                limit=10_000, statuses=[DocStatus.READY, DocStatus.PARTIAL]
            )
        reindex: list[uuid.UUID] = []
        deleted = 0
        for doc in docs:
            points = await index.scroll_doc(doc.id)
            chunk_ids = set()
            async with SessionFactory() as session:
                chunks = await Repos.from_session(session).chunks.list_for_doc(doc.id)
                chunk_ids = {chunk.id for chunk in chunks}
            stale = [
                point
                for point in points
                if point.payload.get("doc_version") != doc.version
                or point.chunk_id not in chunk_ids
            ]
            if stale:
                await index.delete_points([point.chunk_id for point in stale])
                deleted += len(stale)
            if doc.chunk_count > 0 and not points:
                reindex.append(doc.id)
        index_doc_ids = await index.all_doc_ids()
        async with SessionFactory() as session:
            repos = Repos.from_session(session)
            known = {doc.id for doc in docs}
            orphans = [doc_id for doc_id in index_doc_ids if doc_id not in known]
            for doc_id in orphans:
                await index.delete_doc(doc_id)
            for doc_id in reindex:
                await repos.jobs.enqueue(
                    JobKind.REINDEX_DOC, {"doc_id": str(doc_id)}, dedupe_key=f"reindex:{doc_id}"
                )
            await repos.events.log(
                "info",
                "vectors.reconciled",
                data={"deleted_points": deleted, "reindexed": len(reindex), "orphan_docs": len(orphans)},
            )
            await session.commit()

    async def gc_cache(self, job: JobRecord) -> None:
        async with SessionFactory() as session:
            async with session.begin():
                removed = await Repos.from_session(session).cache.purge_expired()
        log.info("cache gc removed %s entries", removed)


__all__ = ["JobHandlers"]
