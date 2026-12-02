"""Shared pytest fixtures. Integration tests need Postgres, Qdrant and the models."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.ingestion.indexer import get_index


@pytest.fixture(autouse=True)
async def _reset_async_clients():
    """Each test gets a fresh event loop: dispose loop-bound clients afterwards."""
    yield
    from app.db.base import engine

    await engine.dispose()
    import app.ingestion.indexer as indexer

    if indexer._index is not None:
        try:
            await indexer._index.client.close()
        except Exception:
            pass
        indexer._index = None


@pytest.fixture
async def client():
    import httpx

    from app.main import app

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as async_client:
        yield async_client


@pytest.fixture
async def workspace(tmp_path: Path, monkeypatch):
    """A temp directory registered as an allowed root, cleaned up afterwards."""
    from app.settings import get_settings

    settings = get_settings()
    root = settings.data_dir / "pytest" / uuid.uuid4().hex
    root.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(settings, "allowed_roots", [*settings.allowed_roots, root])
    sources: list[uuid.UUID] = []
    yield root, sources, settings
    for source_id in sources:
        await purge_source(source_id)


async def purge_source(source_id: uuid.UUID) -> None:
    index = await get_index()
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        docs = await repos.documents.list_documents(
            limit=10_000, source_id=source_id, include_deleted=True
        )
        doc_ids = [doc.id for doc in docs]
    for doc_id in doc_ids:
        await index.delete_doc(doc_id)
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            for doc_id in doc_ids:
                await repos.documents.purge_for_delete(doc_id)
            await repos.sources.delete(source_id)


async def create_local_source(root: Path, *, recursive: bool = False):
    async with SessionFactory() as session:
        async with session.begin():
            from app.sources.paths import uri_from_path

            source = await Repos.from_session(session).sources.create(
                kind="local", uri=uri_from_path(root), display_name=root.name, recursive=recursive
            )
    return source
