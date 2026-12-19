"""Document persistence: insert, replace, soft-delete, listing."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Chunk,
    CollectionMember,
    DocEdge,
    DocEntity,
    Document,
    DocumentAction,
    Relation,
    Source,
)
from app.domain.enums import DocStatus
from app.domain.models import DocumentRecord


class DocumentsRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get(self, doc_id: uuid.UUID, *, include_deleted: bool = False) -> DocumentRecord | None:
        stmt = select(Document).where(Document.id == doc_id)
        if not include_deleted:
            stmt = stmt.where(Document.deleted_at.is_(None))
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        return DocumentRecord.from_row(row) if row else None

    async def get_by_uri(self, source_id: uuid.UUID, canonical_uri: str) -> DocumentRecord | None:
        stmt = select(Document).where(
            Document.source_id == source_id, Document.canonical_uri == canonical_uri
        )
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        return DocumentRecord.from_row(row) if row else None

    async def get_by_provider_id(
        self, source_id: uuid.UUID, provider_file_id: str
    ) -> DocumentRecord | None:
        stmt = select(Document).where(
            Document.source_id == source_id, Document.provider_file_id == provider_file_id
        )
        row = (await self.s.execute(stmt)).scalar_one_or_none()
        return DocumentRecord.from_row(row) if row else None

    async def list_documents(
        self,
        *,
        limit: int = 500,
        offset: int = 0,
        statuses: Sequence[str] | None = None,
        source_id: uuid.UUID | None = None,
        include_deleted: bool = False,
    ) -> list[DocumentRecord]:
        stmt = select(Document)
        if not include_deleted:
            stmt = stmt.where(Document.deleted_at.is_(None))
        if statuses:
            stmt = stmt.where(Document.status.in_(list(statuses)))
        if source_id is not None:
            stmt = stmt.where(Document.source_id == source_id)
        stmt = stmt.order_by(Document.updated_at.desc(), Document.id).limit(limit).offset(offset)
        rows = (await self.s.execute(stmt)).scalars().all()
        return [DocumentRecord.from_row(r) for r in rows]

    async def get_many(self, doc_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, DocumentRecord]:
        if not doc_ids:
            return {}
        rows = (
            (await self.s.execute(select(Document).where(Document.id.in_(list(doc_ids)))))
            .scalars()
            .all()
        )
        return {row.id: DocumentRecord.from_row(row) for row in rows}

    async def count(
        self, *, statuses: Sequence[str] | None = None, include_deleted: bool = False
    ) -> int:
        stmt = select(func.count()).select_from(Document)
        if not include_deleted:
            stmt = stmt.where(Document.deleted_at.is_(None))
        if statuses:
            stmt = stmt.where(Document.status.in_(list(statuses)))
        return int((await self.s.execute(stmt)).scalar_one())

    async def ensure_document(
        self,
        *,
        source_id: uuid.UUID,
        canonical_uri: str,
        rel_path: str,
        title: str,
        mime_type: str,
        modality: str,
        size_bytes: int | None,
        file_mtime: datetime | None,
        raw_hash: str | None,
        parser_version: str,
        embedding_model: str,
        embedding_version: int,
        provider_file_id: str | None = None,
    ) -> DocumentRecord:
        existing = await self.get_by_uri(source_id, canonical_uri)
        if existing is not None:
            await self.s.execute(
                update(Document)
                .where(Document.id == existing.id)
                .values(
                    rel_path=rel_path,
                    title=title,
                    mime_type=mime_type,
                    modality=modality,
                    size_bytes=size_bytes,
                    file_mtime=file_mtime,
                    raw_hash=raw_hash if raw_hash is not None else Document.raw_hash,
                    provider_file_id=provider_file_id or Document.provider_file_id,
                    deleted_at=None,
                    updated_at=func.now(),
                )
            )
            refreshed = await self.get(existing.id, include_deleted=True)
            assert refreshed is not None
            return refreshed

        doc_id = uuid.uuid4()
        stmt = (
            pg_insert(Document)
            .values(
                id=doc_id,
                source_id=source_id,
                canonical_uri=canonical_uri,
                provider_file_id=provider_file_id,
                rel_path=rel_path,
                title=title,
                mime_type=mime_type,
                modality=modality,
                size_bytes=size_bytes,
                file_mtime=file_mtime,
                content_hash="",
                raw_hash=raw_hash,
                version=0,
                summary="",
                topics=[],
                status=DocStatus.PENDING,
                parser_version=parser_version,
                embedding_model=embedding_model,
                embedding_version=embedding_version,
                chunk_count=0,
            )
            .on_conflict_do_nothing(index_elements=["source_id", "canonical_uri"])
            .returning(Document.id)
        )
        inserted = (await self.s.execute(stmt)).scalar_one_or_none()
        await self.s.flush()
        record = await self.get(inserted or doc_id, include_deleted=True)
        if record is None:
            record = await self.get_by_uri(source_id, canonical_uri)
            if record is None:
                raise RuntimeError("document could not be created or loaded")
            await self.s.execute(
                update(Document)
                .where(Document.id == record.id)
                .values(rel_path=rel_path, title=title, deleted_at=None, updated_at=func.now())
            )
            refreshed = await self.get(record.id, include_deleted=True)
            assert refreshed is not None
            return refreshed
        return record

    async def replace_content(
        self,
        doc_id: uuid.UUID,
        *,
        version: int,
        content_hash: str,
        raw_hash: str | None,
        size_bytes: int | None,
        file_mtime: datetime | None,
        summary: str,
        topics: Sequence[str],
        language: str | None,
        status: str,
        parser_version: str,
        embedding_model: str,
        embedding_version: int,
        chunks: Sequence[dict[str, Any]],
        error: str | None = None,
    ) -> None:
        await self.s.execute(delete(Chunk).where(Chunk.doc_id == doc_id))
        if chunks:
            await self.s.execute(
                pg_insert(Chunk).values([{**c, "doc_id": doc_id} for c in chunks])
            )
        await self.s.execute(
            update(Document)
            .where(Document.id == doc_id)
            .values(
                version=version,
                content_hash=content_hash,
                raw_hash=raw_hash,
                size_bytes=size_bytes,
                file_mtime=file_mtime,
                summary=summary,
                topics=list(topics),
                language=language,
                status=status,
                parser_version=parser_version,
                embedding_model=embedding_model,
                embedding_version=embedding_version,
                chunk_count=len(chunks),
                error=error,
                indexed_at=func.now(),
                deleted_at=None,
                updated_at=func.now(),
            )
        )

    async def set_status(
        self, doc_id: uuid.UUID, status: str, *, error: str | None = None
    ) -> None:
        await self.s.execute(
            update(Document)
            .where(Document.id == doc_id)
            .values(status=status, error=error, updated_at=func.now())
        )

    async def mark_processing(self, doc_id: uuid.UUID, *, version: int) -> None:
        await self.s.execute(
            update(Document)
            .where(Document.id == doc_id)
            .values(status=DocStatus.PROCESSING, version=version, updated_at=func.now())
        )

    async def update_enrichment(
        self, doc_id: uuid.UUID, *, summary: str, topics: Sequence[str]
    ) -> None:
        await self.s.execute(
            update(Document)
            .where(Document.id == doc_id)
            .values(summary=summary, topics=list(topics), updated_at=func.now())
        )

    async def set_enriched(self, doc_id: uuid.UUID, *, version: int) -> None:
        await self.s.execute(
            update(Document)
            .where(Document.id == doc_id)
            .values(enriched_version=version, updated_at=func.now())
        )

    async def soft_delete(self, doc_id: uuid.UUID) -> None:
        await self.s.execute(
            update(Document)
            .where(Document.id == doc_id)
            .values(
                status=DocStatus.DELETED,
                deleted_at=func.now(),
                chunk_count=0,
                updated_at=func.now(),
            )
        )

    async def update_canonical_uri(
        self, doc_id: uuid.UUID, *, canonical_uri: str, rel_path: str
    ) -> None:
        await self.s.execute(
            update(Document)
            .where(Document.id == doc_id)
            .values(canonical_uri=canonical_uri, rel_path=rel_path, updated_at=func.now())
        )

    async def list_ids_for_source(self, source_id: uuid.UUID) -> list[uuid.UUID]:
        rows = (
            await self.s.execute(
                select(Document.id).where(
                    Document.source_id == source_id, Document.deleted_at.is_(None)
                )
            )
        ).scalars().all()
        return list(rows)

    async def source_folder_map(self) -> dict[uuid.UUID, tuple[uuid.UUID, str]]:
        """doc_id -> (source_id, parent folder of rel_path)."""
        rows = (
            await self.s.execute(
                select(Document.id, Document.source_id, Document.rel_path).where(
                    Document.deleted_at.is_(None)
                )
            )
        ).all()
        out: dict[uuid.UUID, tuple[uuid.UUID, str]] = {}
        for doc_id, source_id, rel_path in rows:
            parent = rel_path.rsplit("/", 1)[0] if "/" in rel_path else ""
            out[doc_id] = (source_id, parent)
        return out

    async def workspace_revision(self) -> datetime | None:
        docs = (await self.s.execute(select(func.max(Document.updated_at)))).scalar_one_or_none()
        return docs

    async def purge_for_delete(self, doc_id: uuid.UUID) -> None:
        """Delete every child row and soft-delete the document (same transaction)."""
        await self.s.execute(delete(Chunk).where(Chunk.doc_id == doc_id))
        await self.s.execute(delete(Relation).where(Relation.doc_id == doc_id))
        await self.s.execute(delete(DocEntity).where(DocEntity.doc_id == doc_id))
        await self.s.execute(delete(DocumentAction).where(DocumentAction.doc_id == doc_id))
        await self.s.execute(delete(CollectionMember).where(CollectionMember.doc_id == doc_id))
        await self.s.execute(
            delete(DocEdge).where((DocEdge.src_doc_id == doc_id) | (DocEdge.dst_doc_id == doc_id))
        )
        await self.soft_delete(doc_id)

    async def get_document_with_source(self, doc_id: uuid.UUID) -> tuple[Document, Source] | None:
        row = (
            await self.s.execute(
                select(Document, Source)
                .join(Source, Source.id == Document.source_id)
                .where(Document.id == doc_id)
            )
        ).first()
        return (row[0], row[1]) if row else None


__all__ = ["DocumentsRepo"]
