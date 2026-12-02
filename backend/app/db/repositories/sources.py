"""Source configuration persistence."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Source
from app.domain.models import SourceRecord


class SourcesRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def create(
        self,
        *,
        kind: str,
        uri: str,
        display_name: str,
        recursive: bool = True,
        include_globs: Sequence[str] = (),
        exclude_globs: Sequence[str] = (),
        enabled: bool = True,
    ) -> SourceRecord:
        stmt = (
            pg_insert(Source)
            .values(
                id=uuid.uuid4(),
                kind=kind,
                uri=uri,
                display_name=display_name,
                recursive=recursive,
                include_globs=list(include_globs),
                exclude_globs=list(exclude_globs),
                enabled=enabled,
            )
            .on_conflict_do_update(
                index_elements=["kind", "uri"],
                set_={
                    "display_name": display_name,
                    "recursive": recursive,
                    "include_globs": list(include_globs),
                    "exclude_globs": list(exclude_globs),
                    "enabled": enabled,
                    "updated_at": func.now(),
                },
            )
            .returning(Source.id)
        )
        source_id = (await self.s.execute(stmt)).scalar_one()
        record = await self.get(source_id)
        assert record is not None
        return record

    async def get(self, source_id: uuid.UUID) -> SourceRecord | None:
        row = await self.s.get(Source, source_id)
        return SourceRecord.from_row(row) if row else None

    async def get_by_uri(self, kind: str, uri: str) -> SourceRecord | None:
        row = (
            await self.s.execute(select(Source).where(Source.kind == kind, Source.uri == uri))
        ).scalar_one_or_none()
        return SourceRecord.from_row(row) if row else None

    async def list(self, *, enabled_only: bool = False) -> list[SourceRecord]:
        stmt = select(Source).order_by(Source.created_at)
        if enabled_only:
            stmt = stmt.where(Source.enabled.is_(True))
        rows = (await self.s.execute(stmt)).scalars().all()
        return [SourceRecord.from_row(r) for r in rows]

    async def update(
        self,
        source_id: uuid.UUID,
        *,
        enabled: bool | None = None,
        recursive: bool | None = None,
        cursor: dict | None = None,
        last_error: str | None = None,
        scanned: bool = False,
    ) -> SourceRecord | None:
        values: dict = {"updated_at": func.now()}
        if enabled is not None:
            values["enabled"] = enabled
        if recursive is not None:
            values["recursive"] = recursive
        if cursor is not None:
            values["cursor"] = cursor
        if last_error is not None:
            values["last_error"] = last_error
        if scanned:
            values["last_scan_at"] = func.now()
            values["last_error"] = None
        await self.s.execute(update(Source).where(Source.id == source_id).values(**values))
        return await self.get(source_id)

    async def delete(self, source_id: uuid.UUID) -> None:
        await self.s.execute(delete(Source).where(Source.id == source_id))


__all__ = ["SourcesRepo"]
