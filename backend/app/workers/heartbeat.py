"""Worker heartbeat rows so /api/health can report liveness."""

from __future__ import annotations

import asyncio
import logging
import os
import uuid

from sqlalchemy import func
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.db.base import SessionFactory
from app.db.models import WorkerHeartbeat as WorkerHeartbeatRow

log = logging.getLogger("memoir.worker.heartbeat")


class WorkerHeartbeat:
    def __init__(self, worker_id: str | None = None, interval: float = 10.0) -> None:
        self.worker_id = worker_id or f"{os.uname().nodename if hasattr(os, 'uname') else 'worker'}-{uuid.uuid4().hex[:8]}"
        self.interval = interval
        self.status = "idle"
        self._task: asyncio.Task | None = None

    async def beat(self) -> None:
        try:
            async with SessionFactory() as session:
                stmt = (
                    pg_insert(WorkerHeartbeatRow)
                    .values(worker_id=self.worker_id, last_seen=func.now(), status=self.status)
                    .on_conflict_do_update(
                        index_elements=["worker_id"],
                        set_={"last_seen": func.now(), "status": self.status},
                    )
                )
                await session.execute(stmt)
                await session.commit()
        except Exception:
            log.warning("heartbeat failed", exc_info=False)

    async def _loop(self) -> None:
        while True:
            await self.beat()
            await asyncio.sleep(self.interval)

    def start(self) -> None:
        self._task = asyncio.create_task(self._loop(), name="worker-heartbeat")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None


__all__ = ["WorkerHeartbeat"]
