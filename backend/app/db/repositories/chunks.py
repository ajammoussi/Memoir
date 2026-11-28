"""Chunk persistence and hydration."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Chunk, Document
from app.domain.models import ChunkRecord, DocumentRecord


class ChunksRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get(self, chunk_id: uuid.UUID) -> ChunkRecord | None:
        row = await self.s.get(Chunk, chunk_id)
        return ChunkRecord.from_row(row) if row else None

    async def get_many(self, chunk_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, ChunkRecord]:
        if not chunk_ids:
            return {}
        rows = (
            (await self.s.execute(select(Chunk).where(Chunk.id.in_(list(chunk_ids)))))
            .scalars()
            .all()
        )
        return {row.id: ChunkRecord.from_row(row) for row in rows}

    async def list_for_doc(self, doc_id: uuid.UUID) -> list[ChunkRecord]:
        rows = (
            (
                await self.s.execute(
                    select(Chunk).where(Chunk.doc_id == doc_id).order_by(Chunk.chunk_index)
                )
            )
            .scalars()
            .all()
        )
        return [ChunkRecord.from_row(r) for r in rows]

    async def window(
        self, doc_id: uuid.UUID, chunk_index: int, *, radius: int = 1
    ) -> list[ChunkRecord]:
        rows = (
            (
                await self.s.execute(
                    select(Chunk)
                    .where(
                        Chunk.doc_id == doc_id,
                        Chunk.chunk_index >= max(0, chunk_index - radius),
                        Chunk.chunk_index <= chunk_index + radius,
                    )
                    .order_by(Chunk.chunk_index)
                )
            )
            .scalars()
            .all()
        )
        return [ChunkRecord.from_row(r) for r in rows]

    async def hydrate(
        self, chunk_ids: Sequence[uuid.UUID]
    ) -> dict[uuid.UUID, tuple[ChunkRecord, DocumentRecord]]:
        """Load chunks and their documents, skipping rows that no longer exist."""
        if not chunk_ids:
            return {}
        rows = (
            await self.s.execute(
                select(Chunk, Document)
                .join(Document, Document.id == Chunk.doc_id)
                .where(Chunk.id.in_(list(chunk_ids)))
            )
        ).all()
        return {
            chunk.id: (ChunkRecord.from_row(chunk), DocumentRecord.from_row(doc))
            for chunk, doc in rows
        }

    async def texts_for_docs(self, doc_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, list[str]]:
        if not doc_ids:
            return {}
        rows = (
            await self.s.execute(
                select(Chunk.doc_id, Chunk.text)
                .where(Chunk.doc_id.in_(list(doc_ids)))
                .order_by(Chunk.doc_id, Chunk.chunk_index)
            )
        ).all()
        out: dict[uuid.UUID, list[str]] = {}
        for doc_id, text in rows:
            out.setdefault(doc_id, []).append(text)
        return out

    async def count_for_doc(self, doc_id: uuid.UUID) -> int:
        rows = (
            await self.s.execute(select(Chunk.id).where(Chunk.doc_id == doc_id))
        ).scalars().all()
        return len(rows)


__all__ = ["ChunksRepo"]
