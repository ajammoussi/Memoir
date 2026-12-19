"""Structured cache and pipeline event log, both in Postgres."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import CacheEntry, PipelineEvent


class CacheRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def get(self, key: str) -> dict | None:
        row = (
            await self.s.execute(
                select(CacheEntry).where(
                    CacheEntry.key == key,
                    (CacheEntry.expires_at.is_(None)) | (CacheEntry.expires_at > func.now()),
                )
            )
        ).scalar_one_or_none()
        return dict(row.value) if row else None

    async def set(self, key: str, value: dict, *, ttl_seconds: int | None = None) -> None:
        expires = func.now() + func.make_interval(0, 0, 0, 0, 0, 0, ttl_seconds) if ttl_seconds else None
        stmt = (
            pg_insert(CacheEntry)
            .values(key=key, value=value, expires_at=expires)
            .on_conflict_do_update(
                index_elements=["key"],
                set_={"value": value, "expires_at": expires, "created_at": func.now()},
            )
        )
        await self.s.execute(stmt)

    async def purge_expired(self) -> int:
        result = await self.s.execute(
            delete(CacheEntry).where(
                CacheEntry.expires_at.is_not(None), CacheEntry.expires_at < func.now()
            )
        )
        return int(result.rowcount or 0)


class EventsRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def log(
        self,
        level: str,
        event: str,
        *,
        doc_id: uuid.UUID | None = None,
        job_id: uuid.UUID | None = None,
        data: dict[str, Any] | None = None,
    ) -> None:
        self.s.add(
            PipelineEvent(
                level=level, event=event, doc_id=doc_id, job_id=job_id, data=data or {}
            )
        )
        await self.s.flush()

    async def list(self, *, limit: int = 100) -> list[dict]:
        rows = (
            (await self.s.execute(select(PipelineEvent).order_by(PipelineEvent.ts.desc()).limit(limit)))
            .scalars()
            .all()
        )
        return [
            {
                "id": row.id,
                "ts": row.ts.isoformat() if isinstance(row.ts, datetime) else str(row.ts),
                "level": row.level,
                "event": row.event,
                "doc_id": str(row.doc_id) if row.doc_id else None,
                "job_id": str(row.job_id) if row.job_id else None,
                "data": row.data,
            }
            for row in rows
        ]


__all__ = ["CacheRepo", "EventsRepo"]
