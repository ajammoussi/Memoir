"""Durable Postgres job queue with leases, retries and dedupe."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Job
from app.domain.enums import JobStatus
from app.domain.models import JobRecord

CLAIM_SQL = text(
    """
    WITH candidate AS (
      SELECT id FROM jobs
      WHERE status = 'queued' AND run_after <= now()
      ORDER BY priority DESC, created_at
      FOR UPDATE SKIP LOCKED
      LIMIT 1
    )
    UPDATE jobs j
    SET status = 'running',
        attempts = j.attempts + 1,
        lease_until = now() + interval '10 minutes',
        updated_at = now()
    FROM candidate
    WHERE j.id = candidate.id
    RETURNING j.id
    """
)

DEDUPE_WHERE = "dedupe_key IS NOT NULL AND status IN ('queued','running')"


def backoff_seconds(attempts: int) -> int:
    return min(300, 2 ** max(attempts, 1) * 5)


class JobsRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def enqueue(
        self,
        kind: str,
        payload: dict[str, Any] | None = None,
        *,
        dedupe_key: str | None = None,
        priority: int = 0,
        run_after: datetime | None = None,
        max_attempts: int = 3,
    ) -> uuid.UUID:
        values: dict[str, Any] = {
            "id": uuid.uuid4(),
            "kind": kind,
            "payload": payload or {},
            "dedupe_key": dedupe_key,
            "status": JobStatus.QUEUED,
            "priority": priority,
            "max_attempts": max_attempts,
        }
        if run_after is not None:
            values["run_after"] = run_after
        stmt = pg_insert(Job).values(**values)
        if dedupe_key is not None:
            stmt = stmt.on_conflict_do_update(
                index_elements=[Job.kind, Job.dedupe_key],
                index_where=text(DEDUPE_WHERE),
                set_={
                    "payload": payload or {},
                    "run_after": run_after or func.now(),
                    "updated_at": func.now(),
                },
            )
        else:
            stmt = stmt.on_conflict_do_nothing()
        stmt = stmt.returning(Job.id)
        job_id = (await self.s.execute(stmt)).scalar_one_or_none()
        if job_id is None and dedupe_key is not None:
            job_id = (
                await self.s.execute(
                    select(Job.id).where(
                        Job.kind == kind,
                        Job.dedupe_key == dedupe_key,
                        Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]),
                    )
                )
            ).scalar_one_or_none()
        if job_id is None:
            job_id = values["id"]
        await self.s.flush()
        return job_id

    async def claim(self) -> JobRecord | None:
        job_id = (await self.s.execute(CLAIM_SQL)).scalar_one_or_none()
        if job_id is None:
            return None
        await self.s.flush()
        row = await self.s.get(Job, job_id)
        return JobRecord.from_row(row) if row else None

    async def succeed(self, job_id: uuid.UUID) -> None:
        await self.s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                status=JobStatus.SUCCEEDED,
                lease_until=None,
                last_error=None,
                updated_at=func.now(),
            )
        )

    async def fail(self, job_id: uuid.UUID, error: str) -> str:
        row = await self.s.get(Job, job_id)
        if row is None:
            return JobStatus.FAILED
        if row.attempts < row.max_attempts:
            run_after = datetime.now(tz=UTC) + timedelta(
                seconds=backoff_seconds(row.attempts)
            )
            await self.s.execute(
                update(Job)
                .where(Job.id == job_id)
                .values(
                    status=JobStatus.QUEUED,
                    run_after=run_after,
                    lease_until=None,
                    last_error=error[:4000],
                    updated_at=func.now(),
                )
            )
            return JobStatus.QUEUED
        await self.s.execute(
            update(Job)
            .where(Job.id == job_id)
            .values(
                status=JobStatus.FAILED,
                lease_until=None,
                last_error=error[:4000],
                updated_at=func.now(),
            )
        )
        return JobStatus.FAILED

    async def cancel(self, job_id: uuid.UUID) -> None:
        await self.s.execute(
            update(Job)
            .where(Job.id == job_id, Job.status.in_([JobStatus.QUEUED, JobStatus.RUNNING]))
            .values(status=JobStatus.CANCELLED, lease_until=None, updated_at=func.now())
        )

    async def reap(self) -> int:
        expired = (
            await self.s.execute(
                select(Job.id, Job.attempts, Job.max_attempts).where(
                    Job.status == JobStatus.RUNNING,
                    Job.lease_until.is_not(None),
                    Job.lease_until < func.now(),
                )
            )
        ).all()
        for job_id, attempts, max_attempts in expired:
            if attempts >= max_attempts:
                await self.s.execute(
                    update(Job)
                    .where(Job.id == job_id)
                    .values(
                        status=JobStatus.FAILED,
                        lease_until=None,
                        last_error="lease expired",
                        updated_at=func.now(),
                    )
                )
            else:
                await self.s.execute(
                    update(Job)
                    .where(Job.id == job_id)
                    .values(
                        status=JobStatus.QUEUED,
                        lease_until=None,
                        run_after=func.now(),
                        last_error="lease expired; requeued",
                        updated_at=func.now(),
                    )
                )
        return len(expired)

    async def get(self, job_id: uuid.UUID) -> JobRecord | None:
        row = await self.s.get(Job, job_id)
        return JobRecord.from_row(row) if row else None

    async def list(
        self, *, status: str | None = None, limit: int = 50, kind: str | None = None
    ) -> list[JobRecord]:
        stmt = select(Job)
        if status:
            stmt = stmt.where(Job.status == status)
        if kind:
            stmt = stmt.where(Job.kind == kind)
        stmt = stmt.order_by(Job.created_at.desc()).limit(limit)
        rows = (await self.s.execute(stmt)).scalars().all()
        return [JobRecord.from_row(r) for r in rows]

    async def counts(self) -> dict[str, int]:
        rows = (
            await self.s.execute(select(Job.status, func.count()).group_by(Job.status))
        ).all()
        out = {status: int(count) for status, count in rows}
        for status in JobStatus:
            out.setdefault(status.value, 0)
        return out

    async def last_updated(self) -> datetime | None:
        return (await self.s.execute(select(func.max(Job.updated_at)))).scalar_one_or_none()


__all__ = ["JobsRepo", "backoff_seconds"]
