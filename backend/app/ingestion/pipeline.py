"""Two-phase ingestion: vectors first, then the Postgres transaction.

Order of operations (see docs/ARCHITECTURE.md):
  parse -> chunk -> enrich -> embed -> upsert new Qdrant version
  -> transaction: replace chunks + bump document version + enqueue edges
  -> delete stale vectors
A failure before the transaction leaves the previous version searchable.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.domain.enums import DocStatus, JobKind
from app.domain.errors import DocumentMissing
from app.domain.models import DocumentRecord
from app.ingestion.chunker import ChunkDraft, chunk_document
from app.ingestion.embeddings import ModelRuntime, get_runtime
from app.ingestion.enrich import summarize_document
from app.ingestion.extractors.base import ExtractContext, ParsedDocument
from app.ingestion.extractors.registry import extract, is_supported
from app.ingestion.indexer import ChunkIndex, ChunkPoint, get_index, point_id
from app.kg.topics import extract_topics
from app.llm.ollama import OllamaClient, get_llm
from app.settings import Settings, get_settings
from app.sources.paths import path_from_uri

log = logging.getLogger("memoir.pipeline")

INDEXED_STATUSES = {DocStatus.READY, DocStatus.PARTIAL}


@dataclass
class IngestResult:
    doc_id: uuid.UUID
    status: str
    version: int
    chunk_count: int = 0
    point_count: int = 0
    unchanged: bool = False
    warnings: list[str] = field(default_factory=list)


class IngestionPipeline:
    def __init__(
        self,
        settings: Settings | None = None,
        *,
        index: ChunkIndex | None = None,
        runtime: ModelRuntime | None = None,
        llm: OllamaClient | None = None,
        on_ready=None,
    ) -> None:
        self.settings = settings or get_settings()
        self._index = index
        self._runtime = runtime
        self._llm = llm
        self.on_ready = on_ready

    async def _get_index(self) -> ChunkIndex:
        return self._index or await get_index()

    async def _get_runtime(self) -> ModelRuntime:
        return self._runtime or await get_runtime()

    async def _get_llm(self) -> OllamaClient:
        return self._llm or get_llm()

    def extract_context(self) -> ExtractContext:
        llm = self._llm

        async def caption(data: bytes, mime: str) -> str | None:
            client = llm or await self._get_llm()
            return await client.caption_image(data, mime)

        return ExtractContext(
            caption=caption,
            ocr_enabled=self.settings.ocr_enabled,
            vlm_enabled=self.settings.vlm_enabled,
            max_chars=5_000_000,
            whisper_model=self.settings.whisper_model,
            whisper_device=self.settings.whisper_device,
        )

    async def ingest_document(
        self, doc_id: uuid.UUID, *, local_path: Path | None = None, force: bool = False
    ) -> IngestResult:
        async with SessionFactory() as session:
            repos = Repos.from_session(session)
            doc = await repos.documents.get(doc_id, include_deleted=True)
            if doc is None:
                raise DocumentMissing(f"document {doc_id} not found")
            source = await repos.sources.get(doc.source_id)
        if source is None:
            raise DocumentMissing(f"document {doc_id} references a missing source")

        path = local_path or self._local_path(doc)
        if not path.exists():
            await self._mark_failed(doc_id, f"file not found: {path}")
            return IngestResult(doc_id=doc_id, status=DocStatus.FAILED, version=doc.version)

        stat = path.stat()
        raw_hash = await self._hash_file(path)
        if not force and self._is_unchanged(doc, raw_hash, stat):
            async with SessionFactory() as session:
                repos = Repos.from_session(session)
                await repos.documents.ensure_document(
                    source_id=doc.source_id,
                    canonical_uri=doc.canonical_uri,
                    rel_path=doc.rel_path,
                    title=doc.title,
                    mime_type=doc.mime_type,
                    modality=doc.modality,
                    size_bytes=stat.st_size,
                    file_mtime=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                    raw_hash=raw_hash,
                    parser_version=doc.parser_version,
                    embedding_model=doc.embedding_model,
                    embedding_version=doc.embedding_version,
                    provider_file_id=doc.provider_file_id,
                )
                await session.commit()
            return IngestResult(
                doc_id=doc_id,
                status=doc.status,
                version=doc.version,
                chunk_count=doc.chunk_count,
                unchanged=True,
            )

        if not is_supported(path):
            await self._mark_failed(doc_id, f"unsupported file type: {path.suffix}")
            return IngestResult(doc_id=doc_id, status=DocStatus.FAILED, version=doc.version)

        if stat.st_size > self.settings.max_file_mb * 1024 * 1024:
            await self._mark_failed(doc_id, f"file exceeds {self.settings.max_file_mb} MB")
            return IngestResult(doc_id=doc_id, status=DocStatus.FAILED, version=doc.version)

        parsed: ParsedDocument = await extract(path, self.extract_context())
        new_version = doc.version + 1

        ctx_hash = hashlib.sha256(parsed.text.encode("utf-8")).hexdigest()
        llm = await self._get_llm()
        cache = _CacheProxy()
        warnings = list(parsed.warnings)
        summary = ""
        topics: list[str] = []
        if parsed.text.strip():
            summary, used_llm = await summarize_document(
                title=doc.title,
                text=parsed.text,
                content_hash=ctx_hash,
                llm=llm,
                model=self.settings.ollama_chat_model,
                prompt_version=self.settings.prompt_version,
                cache=cache,
            )
            topics = extract_topics(parsed.text)
            if not used_llm:
                warnings.append("summary_fallback")

        drafts: list[ChunkDraft] = []
        if parsed.text.strip():
            drafts = chunk_document(
                parsed,
                title=doc.title,
                modality=doc.modality,
                max_tokens=self.settings.chunk_tokens,
                overlap_tokens=self.settings.chunk_overlap_tokens,
            )
        if not drafts:
            warnings.append("no_chunks")

        index = await self._get_index()
        chunk_ids = [
            point_id(doc_id, draft.chunk_index, draft.content_hash) for draft in drafts
        ]
        points: list[ChunkPoint] = []
        if drafts:
            runtime = await self._get_runtime()
            dense_vectors, sparse_vectors = await runtime.embed_documents(
                [draft.embed_text for draft in drafts]
            )
            for draft, chunk_id, dense, sparse in zip(
                drafts, chunk_ids, dense_vectors, sparse_vectors, strict=True
            ):
                points.append(
                    ChunkPoint(
                        chunk_id=chunk_id,
                        chunk_index=draft.chunk_index,
                        dense=dense,
                        sparse=sparse,
                        payload={
                            "doc_id": str(doc_id),
                            "source_id": str(doc.source_id),
                            "modality": doc.modality,
                            "mime_type": doc.mime_type,
                            "page_start": draft.page_start,
                            "page_end": draft.page_end,
                            "section_path": list(draft.section_path),
                            "content_hash": draft.content_hash,
                            "embedding_model": self.settings.embedding_model,
                            "embedding_version": self.settings.embedding_version,
                        },
                    )
                )
            await index.upsert_chunks(doc_id, new_version, points)

        status = DocStatus.PARTIAL if (parsed.partial or not drafts) else DocStatus.READY
        try:
            async with SessionFactory() as session:
                async with session.begin():
                    repos = Repos.from_session(session)
                    await repos.documents.replace_content(
                        doc_id,
                        version=new_version,
                        content_hash=ctx_hash,
                        raw_hash=raw_hash,
                        size_bytes=stat.st_size,
                        file_mtime=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                        summary=summary,
                        topics=topics,
                        language=parsed.metadata.get("language"),
                        status=status,
                        parser_version=self.settings.parser_version,
                        embedding_model=self.settings.embedding_model,
                        embedding_version=self.settings.embedding_version,
                        chunks=[
                            {
                                "id": chunk_id,
                                "chunk_index": draft.chunk_index,
                                "text": draft.text,
                                "embed_text": draft.embed_text,
                                "content_hash": draft.content_hash,
                                "token_count": draft.token_count,
                                "char_start": draft.char_start,
                                "char_end": draft.char_end,
                                "page_start": draft.page_start,
                                "page_end": draft.page_end,
                                "section_path": list(draft.section_path),
                                "chunk_metadata": {**draft.metadata, "warnings": warnings},
                            }
                            for chunk_id, draft in zip(chunk_ids, drafts, strict=True)
                        ],
                        error=None,
                    )
                    await repos.jobs.enqueue(
                        JobKind.REBUILD_EDGES,
                        {"doc_id": str(doc_id)},
                        dedupe_key=f"edges:{doc_id}",
                    )
                    await repos.jobs.enqueue(
                        JobKind.REBUILD_EDGES,
                        {"all": True},
                        dedupe_key="edges:global",
                        run_after=datetime.now(tz=UTC) + timedelta(seconds=20),
                    )
                    await repos.events.log(
                        "info",
                        "ingest.completed",
                        doc_id=doc_id,
                        data={
                            "version": new_version,
                            "status": status,
                            "chunks": len(drafts),
                            "warnings": warnings,
                        },
                    )
        except Exception:
            log.exception("postgres commit failed for %s", doc_id)
            if doc.status not in INDEXED_STATUSES:
                await self._mark_failed(doc_id, "database commit failed")
            raise

        try:
            if drafts:
                await index.delete_stale(doc_id, chunk_ids)
            else:
                await index.delete_doc(doc_id)
        except Exception:
            log.exception("stale vector cleanup failed for %s", doc_id)
            warnings.append("stale_vectors_pending")

        if points:
            try:
                centroid = _mean(dense_vectors)
                await index.upsert_centroid(doc_id, new_version, centroid, topics)
            except Exception:
                log.warning("centroid upsert failed for %s", doc_id)

        if self.on_ready is not None:
            try:
                await self.on_ready(doc_id)
            except Exception:
                log.exception("knowledge-graph enrich failed for %s", doc_id)
                warnings.append("kg_enrich_failed")
            finally:
                try:
                    async with SessionFactory() as session:
                        async with session.begin():
                            repos = Repos.from_session(session)
                            await repos.documents.set_enriched(doc_id, version=new_version)
                except Exception:
                    log.exception("enrichment marker update failed for %s", doc_id)

        return IngestResult(
            doc_id=doc_id,
            status=status,
            version=new_version,
            chunk_count=len(drafts),
            point_count=len(points),
            warnings=warnings,
        )

    # ── helpers ────────────────────────────────────────────────
    @staticmethod
    def _local_path(doc: DocumentRecord) -> Path:
        return path_from_uri(doc.canonical_uri)

    def _is_unchanged(self, doc: DocumentRecord, raw_hash: str, stat) -> bool:
        return (
            doc.raw_hash == raw_hash
            and doc.parser_version == self.settings.parser_version
            and doc.embedding_model == self.settings.embedding_model
            and doc.embedding_version == self.settings.embedding_version
            and doc.status in INDEXED_STATUSES
            and doc.deleted_at is None
        )

    @staticmethod
    async def _hash_file(path: Path) -> str:
        digest = hashlib.sha256()
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
        return digest.hexdigest()

    async def _mark_failed(self, doc_id: uuid.UUID, error: str) -> None:
        async with SessionFactory() as session:
            async with session.begin():
                repos = Repos.from_session(session)
                doc = await repos.documents.get(doc_id, include_deleted=True)
                if doc is None or doc.status in INDEXED_STATUSES:
                    return
                await repos.documents.set_status(doc_id, DocStatus.FAILED, error=error[:2000])
                await repos.events.log("error", "ingest.failed", doc_id=doc_id, data={"error": error})


class _CacheProxy:
    """Small adapter so enrichment can cache without importing the repos layer."""

    async def get(self, key: str) -> dict | None:
        async with SessionFactory() as session:
            return await Repos.from_session(session).cache.get(key)

    async def set(self, key: str, value: dict) -> None:
        async with SessionFactory() as session:
            async with session.begin():
                await Repos.from_session(session).cache.set(key, value)


def _mean(vectors: list[list[float]]) -> list[float]:
    if not vectors:
        return []
    dim = len(vectors[0])
    total = [0.0] * dim
    for vector in vectors:
        for index, value in enumerate(vector):
            total[index] += value
    mean = [value / len(vectors) for value in total]
    norm = sum(value * value for value in mean) ** 0.5 or 1.0
    return [value / norm for value in mean]


__all__ = ["IngestResult", "IngestionPipeline"]
