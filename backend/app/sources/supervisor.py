"""Source supervisor: one watcher/poller task per enabled source, reconciled every 5 s."""

from __future__ import annotations

import asyncio
import logging
import uuid

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.domain.enums import SourceKind
from app.settings import Settings, get_settings

log = logging.getLogger("memoir.sources.supervisor")


class SourceSupervisor:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self.tasks: dict[uuid.UUID, asyncio.Task] = {}
        self.stops: dict[uuid.UUID, asyncio.Event] = {}
        self.reconciled: set[uuid.UUID] = set()
        self.last_start: dict[uuid.UUID, float] = {}
        self._stop = asyncio.Event()
        self._loop_task: asyncio.Task | None = None

    async def start(self) -> None:
        self._loop_task = asyncio.create_task(self._loop(), name="source-supervisor")

    async def stop(self) -> None:
        self._stop.set()
        for stop in self.stops.values():
            stop.set()
        for task in self.tasks.values():
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks.values(), return_exceptions=True)
        if self._loop_task is not None:
            self._loop_task.cancel()
            try:
                await self._loop_task
            except asyncio.CancelledError:
                pass

    async def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                await self._reconcile_tasks()
            except Exception:
                log.exception("source supervisor cycle failed")
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=5.0)
            except TimeoutError:
                continue

    async def _reconcile_tasks(self) -> None:
        async with SessionFactory() as session:
            sources = await Repos.from_session(session).sources.list()
        enabled = {source.id: source for source in sources if source.enabled}
        loop_time = asyncio.get_running_loop().time()
        for source_id, source in enabled.items():
            if source_id not in self.tasks or self.tasks[source_id].done():
                last = self.last_start.get(source_id, 0.0)
                if loop_time - last < 30.0:
                    continue
                self.last_start[source_id] = loop_time
                stop = asyncio.Event()
                self.stops[source_id] = stop
                if source.kind == SourceKind.LOCAL:
                    from app.sources.local import watch_source

                    coro = watch_source(source, stop, settings=self.settings)
                else:
                    from app.sources.cloud.poller import poll_loop

                    coro = poll_loop(source_id, stop, settings=self.settings)
                self.tasks[source_id] = asyncio.create_task(coro, name=f"source-{source_id}")
                log.info("started %s task for source %s", source.kind, source_id)
            if source_id not in self.reconciled:
                self.reconciled.add(source_id)
                async with SessionFactory() as session:
                    async with session.begin():
                        await Repos.from_session(session).jobs.enqueue(
                            "reconcile_source",
                            {"source_id": str(source_id)},
                            dedupe_key=f"reconcile:{source_id}",
                            priority=5,
                        )
        for source_id in list(self.tasks):
            if source_id in enabled:
                continue
            self.stops[source_id].set()
            self.tasks[source_id].cancel()
            self.tasks.pop(source_id, None)
            self.stops.pop(source_id, None)
            self.last_start.pop(source_id, None)
            self.reconciled.discard(source_id)


__all__ = ["SourceSupervisor"]
