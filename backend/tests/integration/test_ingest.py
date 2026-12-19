from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.ingestion.extractors.registry import mime_for, modality_for
from app.ingestion.indexer import get_index
from app.ingestion.jobs import JobHandlers
from app.ingestion.pipeline import IngestionPipeline
from app.sources.paths import uri_from_path

pytestmark = pytest.mark.integration

CONTENT = """# Revenue review

## Q3 results

We ran an enterprise price increase of 18% starting in July 2025. Churn rose to 4.2% in the
first cohort and Acme Corp escalated to their account team.

TODO: send the revised pricing deck to Acme by 2026-01-15.
"""

UPDATED = """# Revenue review

## Q3 results

We ran an enterprise price increase of 22% starting in August 2025. Churn rose to 6.1% in the
first cohort and Acme Corp asked for a rollback.

Decision: keep the increase for annual contracts only.
"""


async def _ingest(path: Path, source_id, settings, *, on_ready=None):
    stat = path.stat()
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            doc = await repos.documents.ensure_document(
                source_id=source_id,
                canonical_uri=uri_from_path(path),
                rel_path=path.name,
                title=path.stem,
                mime_type=mime_for(path),
                modality=modality_for(path),
                size_bytes=stat.st_size,
                file_mtime=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                raw_hash=None,
                parser_version=settings.parser_version,
                embedding_model=settings.embedding_model,
                embedding_version=settings.embedding_version,
            )
    pipeline = IngestionPipeline(settings=settings, on_ready=on_ready)
    result = await pipeline.ingest_document(doc.id)
    return doc.id, result


async def _doc_row(doc_id):
    async with SessionFactory() as session:
        return await Repos.from_session(session).documents.get(doc_id, include_deleted=True)


async def test_ingest_is_idempotent(workspace):
    root, sources, settings = workspace
    from tests.conftest import create_local_source

    source = await create_local_source(root)
    sources.append(source.id)
    path = root / "revenue.md"
    path.write_text(CONTENT, encoding="utf-8")

    doc_id, first = await _ingest(path, source.id, settings)
    assert first.status == "ready"
    assert first.chunk_count > 0
    index = await get_index()
    assert await index.count(doc_id) == first.chunk_count

    doc_id_2, second = await _ingest(path, source.id, settings)
    assert doc_id_2 == doc_id
    assert second.unchanged is True
    assert await index.count(doc_id) == first.chunk_count


async def test_update_increments_version_and_replaces_vectors(workspace):
    root, sources, settings = workspace
    from tests.conftest import create_local_source

    source = await create_local_source(root)
    sources.append(source.id)
    path = root / "revenue.md"
    path.write_text(CONTENT, encoding="utf-8")
    doc_id, first = await _ingest(path, source.id, settings)

    await asyncio.sleep(0.05)
    path.write_text(UPDATED, encoding="utf-8")
    _, second = await _ingest(path, source.id, settings)

    row = await _doc_row(doc_id)
    assert row.version == first.version + 1
    index = await get_index()
    points = await index.scroll_doc(doc_id)
    assert len(points) == second.chunk_count
    async with SessionFactory() as session:
        chunks = await Repos.from_session(session).chunks.list_for_doc(doc_id)
    assert any("22%" in chunk.text for chunk in chunks)
    assert all(p.payload.get("doc_version") == row.version for p in points)


async def test_delete_removes_vectors_and_children(workspace):
    root, sources, settings = workspace
    from tests.conftest import create_local_source

    source = await create_local_source(root)
    sources.append(source.id)
    path = root / "revenue.md"
    path.write_text(CONTENT, encoding="utf-8")
    doc_id, _ = await _ingest(path, source.id, settings)

    handlers = JobHandlers(settings=settings)
    from app.domain.models import JobRecord

    job = JobRecord(
        id=__import__("uuid").uuid4(),
        kind="delete_doc",
        payload={"doc_id": str(doc_id)},
        dedupe_key=None,
        status="running",
        priority=0,
        attempts=1,
        max_attempts=3,
        run_after=datetime.now(tz=UTC),
        lease_until=None,
        last_error=None,
        created_at=datetime.now(tz=UTC),
        updated_at=datetime.now(tz=UTC),
    )
    await handlers.handle(job)
    row = await _doc_row(doc_id)
    assert row.status == "deleted"
    index = await get_index()
    assert await index.count(doc_id) == 0
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        assert await repos.chunks.list_for_doc(doc_id) == []
        assert await repos.graph.incident_edges([doc_id]) == []


async def test_unsupported_file_is_marked_failed(workspace):
    root, sources, settings = workspace
    from tests.conftest import create_local_source

    source = await create_local_source(root)
    sources.append(source.id)
    path = root / "video.mp4"
    path.write_bytes(b"\x00\x01")
    doc_id, result = await _ingest(path, source.id, settings)
    assert result.status == "failed"


async def test_metadata_and_summary_are_stored(workspace):
    root, sources, settings = workspace
    from tests.conftest import create_local_source

    source = await create_local_source(root)
    sources.append(source.id)
    path = root / "revenue.md"
    path.write_text(CONTENT, encoding="utf-8")
    doc_id, _ = await _ingest(path, source.id, settings)
    row = await _doc_row(doc_id)
    assert row.topics
    assert row.summary
    assert len(row.content_hash) == 64


async def test_document_file_serves_local_original(client, workspace):
    root, sources, settings = workspace
    from tests.conftest import create_local_source

    source = await create_local_source(root)
    sources.append(source.id)
    path = root / "revenue.md"
    path.write_text(CONTENT, encoding="utf-8")
    doc_id, _ = await _ingest(path, source.id, settings)

    response = await client.get(f"/api/documents/{doc_id}/file")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/markdown")
    assert response.headers["content-disposition"].startswith("inline;")
    assert CONTENT in response.text.replace("\r\n", "\n")
