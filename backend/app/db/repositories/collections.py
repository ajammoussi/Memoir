"""Theme/collection persistence and action-item persistence."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import date

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Collection, CollectionMember, Document, DocumentAction
from app.domain.models import ActionRecord, CollectionRecord


class CollectionsRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def replace_all(
        self, collections: Sequence[dict], memberships: dict[uuid.UUID, uuid.UUID]
    ) -> None:
        """Replace the whole collection set in one transaction.

        `collections` items: {id, label, summary, algorithm}
        `memberships`: doc_id -> collection_id
        """
        await self.s.execute(delete(Collection))
        if collections:
            await self.s.execute(pg_insert(Collection).values(list(collections)))
        if memberships:
            await self.s.execute(
                pg_insert(CollectionMember).values(
                    [
                        {"collection_id": cid, "doc_id": doc_id, "weight": 1.0}
                        for doc_id, cid in memberships.items()
                    ]
                )
            )

    async def list(self) -> list[CollectionRecord]:
        rows = (
            await self.s.execute(
                select(Collection, func.count(CollectionMember.doc_id).label("doc_count"))
                .outerjoin(CollectionMember, CollectionMember.collection_id == Collection.id)
                .group_by(Collection.id)
                .order_by(func.count(CollectionMember.doc_id).desc(), Collection.label)
            )
        ).all()
        out: list[CollectionRecord] = []
        for collection, doc_count in rows:
            record = CollectionRecord.from_row(collection)
            out.append(
                CollectionRecord(
                    id=record.id,
                    label=record.label,
                    summary=record.summary,
                    algorithm=record.algorithm,
                    doc_count=int(doc_count),
                )
            )
        return out

    async def get(self, collection_id: uuid.UUID) -> CollectionRecord | None:
        row = await self.s.get(Collection, collection_id)
        return CollectionRecord.from_row(row) if row else None

    async def doc_ids(self, collection_id: uuid.UUID) -> list[uuid.UUID]:
        return list(
            (
                await self.s.execute(
                    select(CollectionMember.doc_id).where(
                        CollectionMember.collection_id == collection_id
                    )
                )
            ).scalars().all()
        )

    async def membership_map(self) -> dict[uuid.UUID, uuid.UUID]:
        rows = (
            await self.s.execute(select(CollectionMember.doc_id, CollectionMember.collection_id))
        ).all()
        return {doc_id: collection_id for doc_id, collection_id in rows}

    async def labels(self) -> dict[uuid.UUID, str]:
        rows = (await self.s.execute(select(Collection.id, Collection.label))).all()
        return {cid: label for cid, label in rows}

    async def clear(self) -> None:
        await self.s.execute(delete(Collection))


class ActionsRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def replace_for_doc(self, doc_id: uuid.UUID, actions: Sequence[dict]) -> None:
        await self.s.execute(delete(DocumentAction).where(DocumentAction.doc_id == doc_id))
        if actions:
            await self.s.execute(
                pg_insert(DocumentAction).values([{**a, "doc_id": doc_id} for a in actions])
            )

    async def for_doc(self, doc_id: uuid.UUID) -> list[ActionRecord]:
        rows = (
            (
                await self.s.execute(
                    select(DocumentAction)
                    .where(DocumentAction.doc_id == doc_id)
                    .order_by(DocumentAction.due_date.asc().nulls_last(), DocumentAction.created_at)
                )
            )
            .scalars()
            .all()
        )
        return [ActionRecord.from_row(r) for r in rows]

    async def list(
        self,
        *,
        status: str | None = "open",
        due_before: date | None = None,
        doc_ids: Sequence[uuid.UUID] | None = None,
        limit: int = 200,
    ) -> list[ActionRecord]:
        stmt = (
            select(DocumentAction, Document.rel_path)
            .join(Document, Document.id == DocumentAction.doc_id)
            .where(Document.deleted_at.is_(None))
        )
        if status:
            stmt = stmt.where(DocumentAction.status == status)
        if due_before is not None:
            stmt = stmt.where(DocumentAction.due_date <= due_before)
        if doc_ids:
            stmt = stmt.where(DocumentAction.doc_id.in_(list(doc_ids)))
        stmt = stmt.order_by(
            DocumentAction.due_date.asc().nulls_last(), DocumentAction.created_at
        ).limit(limit)
        rows = (await self.s.execute(stmt)).all()
        out = []
        for action, rel_path in rows:
            record = ActionRecord.from_row(action)
            out.append(
                ActionRecord(
                    id=record.id,
                    doc_id=record.doc_id,
                    chunk_id=record.chunk_id,
                    text=record.text,
                    text_hash=record.text_hash,
                    kind=record.kind,
                    due_date=record.due_date,
                    owner=record.owner,
                    confidence=record.confidence,
                    extractor=record.extractor,
                    evidence_quote=record.evidence_quote,
                    status=record.status,
                    file_name=rel_path.rsplit("/", 1)[-1],
                )
            )
        return out

    async def open_for_docs(self, doc_ids: Sequence[uuid.UUID], *, limit: int = 10) -> list[ActionRecord]:
        if not doc_ids:
            return []
        rows = (
            (
                await self.s.execute(
                    select(DocumentAction, Document.rel_path)
                    .join(Document, Document.id == DocumentAction.doc_id)
                    .where(
                        DocumentAction.doc_id.in_(list(doc_ids)),
                        DocumentAction.status == "open",
                    )
                    .order_by(
                        DocumentAction.due_date.asc().nulls_last(), DocumentAction.created_at
                    )
                    .limit(limit)
                )
            )
            .all()
        )
        out = []
        for action, rel_path in rows:
            record = ActionRecord.from_row(action)
            out.append(
                ActionRecord(
                    id=record.id,
                    doc_id=record.doc_id,
                    chunk_id=record.chunk_id,
                    text=record.text,
                    text_hash=record.text_hash,
                    kind=record.kind,
                    due_date=record.due_date,
                    owner=record.owner,
                    confidence=record.confidence,
                    extractor=record.extractor,
                    evidence_quote=record.evidence_quote,
                    status=record.status,
                    file_name=rel_path.rsplit("/", 1)[-1],
                )
            )
        return out

    async def count_open(self) -> int:
        return int(
            (
                await self.s.execute(
                    select(func.count())
                    .select_from(DocumentAction)
                    .where(DocumentAction.status == "open")
                )
            ).scalar_one()
        )


__all__ = ["ActionsRepo", "CollectionsRepo"]
