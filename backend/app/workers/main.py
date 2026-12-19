"""Worker process: source supervisors + durable job loop.

    python -m app.workers.main
"""

from __future__ import annotations

import asyncio
import logging
import signal

from app.db.base import SessionFactory, dispose_engine
from app.db.repositories import Repos
from app.ingestion.indexer import get_index
from app.ingestion.jobs import JobHandlers
from app.ingestion.pipeline import IngestionPipeline
from app.kg.service import on_document_ready
from app.settings import get_settings
from app.sources.supervisor import SourceSupervisor
from app.workers.heartbeat import WorkerHeartbeat

log = logging.getLogger("memoir.worker")


class Worker:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.heartbeat = WorkerHeartbeat(interval=10.0)
        self.handlers = JobHandlers(
            settings=self.settings,
            pipeline=IngestionPipeline(settings=self.settings, on_ready=on_document_ready),
        )
        self.supervisor = SourceSupervisor(settings=self.settings)
        self._stop = asyncio.Event()

    async def run(self) -> None:
        logging.basicConfig(
            level=getattr(logging, self.settings.log_level.upper(), logging.INFO),
            format="%(asctime)s %(levelname)-8s %(name)s %(message)s",
        )
        await get_index()
        self.heartbeat.start()
        await self.supervisor.start()
        log.info("worker started")
        last_reap = 0.0
        try:
            while not self._stop.is_set():
                now = asyncio.get_running_loop().time()
                if now - last_reap > 60:
                    await self._reap()
                    last_reap = now
                job = await self._claim()
                if job is None:
                    await asyncio.sleep(0.25)
                    continue
                await self._run(job)
        finally:
            await self.supervisor.stop()
            await self.heartbeat.stop()
            await dispose_engine()
            log.info("worker stopped")

    async def _claim(self):
        async with SessionFactory() as session:
            async with session.begin():
                job = await Repos.from_session(session).jobs.claim()
        return job

    async def _run(self, job) -> None:
        self.heartbeat.status = f"running:{job.kind}"
        try:
            await self.handlers.handle(job)
        except Exception as exc:
            log.exception("job %s (%s) failed", job.id, job.kind)
            async with SessionFactory() as session:
                async with session.begin():
                    repos = Repos.from_session(session)
                    status = await repos.jobs.fail(job.id, str(exc))
                    await repos.events.log(
                        "error",
                        "job.failed",
                        job_id=job.id,
                        data={"kind": job.kind, "error": str(exc)[:1000], "status": status},
                    )
        else:
            async with SessionFactory() as session:
                async with session.begin():
                    repos = Repos.from_session(session)
                    await repos.jobs.succeed(job.id)
                    await repos.events.log(
                        "info", "job.succeeded", job_id=job.id, data={"kind": job.kind}
                    )
        finally:
            self.heartbeat.status = "idle"

    async def _reap(self) -> None:
        try:
            async with SessionFactory() as session:
                async with session.begin():
                    await Repos.from_session(session).jobs.reap()
        except Exception:
            log.warning("reap failed", exc_info=True)

    def stop(self) -> None:
        self._stop.set()


async def main() -> None:
    worker = Worker()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, worker.stop)
        except NotImplementedError:  # Windows
            pass
    try:
        await worker.run()
    except KeyboardInterrupt:
        worker.stop()


if __name__ == "__main__":
    asyncio.run(main())


__all__ = ["Worker", "main"]
