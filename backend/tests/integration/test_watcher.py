from __future__ import annotations

import asyncio
import uuid

import pytest
from watchfiles import Change

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.sources.local import enqueue_ingest, reconcile_batch, watch_source
from app.sources.paths import uri_from_path
from tests.conftest import create_local_source

pytestmark = pytest.mark.integration


async def _wait_for_job(source_id: uuid.UUID, timeout: float = 12.0) -> list:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        async with SessionFactory() as session:
            repos = Repos.from_session(session)
            jobs = await repos.jobs.list(limit=50)
            docs = await repos.documents.list_documents(limit=100, source_id=source_id)
        relevant = [
            job
            for job in jobs
            if job.kind == "ingest_file"
            and any(str(doc.id) == job.payload.get("doc_id") for doc in docs)
        ]
        if relevant:
            return relevant
        await asyncio.sleep(0.4)
    return []


async def test_watcher_enqueues_ingest_for_new_file(workspace):
    root, sources, settings = workspace
    source = await create_local_source(root, recursive=True)
    sources.append(source.id)
    stop = asyncio.Event()
    task = asyncio.create_task(watch_source(source, stop, settings=settings))
    try:
        await asyncio.sleep(0.8)
        (root / "new_note.md").write_text("# New note\n\nPricing notes for enterprise.", encoding="utf-8")
        jobs = await _wait_for_job(source.id)
        assert jobs, "watcher did not enqueue an ingest job within the timeout"
        async with SessionFactory() as session:
            repos = Repos.from_session(session)
            doc = await repos.documents.get_by_uri(source.id, uri_from_path(root / "new_note.md"))
        assert doc is not None
        assert doc.rel_path == "new_note.md"
    finally:
        stop.set()
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)


async def test_move_detection_keeps_doc_id(workspace):
    root, sources, settings = workspace
    source = await create_local_source(root)
    sources.append(source.id)
    original = root / "before.md"
    original.write_text("# Before\n\nEnterprise pricing notes.", encoding="utf-8")
    doc_id = await enqueue_ingest(source, original, settings)
    assert doc_id is not None

    renamed = root / "after.md"
    original.rename(renamed)
    stats = await reconcile_batch(
        source,
        {(Change.deleted, str(original)), (Change.added, str(renamed))},
        settings,
    )
    assert stats["moved"] == 1
    assert stats["ingested"] == 0
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        moved = await repos.documents.get_by_uri(source.id, uri_from_path(renamed))
    assert moved is not None
    assert moved.id == doc_id


async def test_delete_event_enqueues_delete_job(workspace):
    root, sources, settings = workspace
    source = await create_local_source(root)
    sources.append(source.id)
    path = root / "gone.md"
    path.write_text("# Gone\n\nTemporary.", encoding="utf-8")
    await enqueue_ingest(source, path, settings)
    path.unlink()
    stats = await reconcile_batch(source, {(Change.deleted, str(path))}, settings)
    assert stats["deleted"] == 1
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        jobs = await repos.jobs.list(limit=50)
    assert any(job.kind == "delete_doc" for job in jobs)


async def test_source_path_outside_allowed_roots_is_rejected(client):
    response = await client.post(
        "/api/sources",
        json={"kind": "local", "uri": "C:/Windows/System32"},
    )
    assert response.status_code == 400
    body = response.json()
    assert "allowed roots" in body["detail"]


async def test_ingest_rejects_traversal(client):
    response = await client.post("/api/ingest", json={"path": "../../etc/passwd"})
    assert response.status_code == 400
