from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.ingestion.extractors.registry import mime_for, modality_for
from app.ingestion.indexer import get_index
from app.ingestion.jobs import JobHandlers
from app.ingestion.pipeline import IngestionPipeline
from app.kg.collections import rebuild_collections
from app.kg.edges import rebuild_all_edges
from app.sources.paths import uri_from_path
from tests.conftest import create_local_source

pytestmark = pytest.mark.integration

DOCS = {
    "pricing.md": """# Enterprise pricing

Enterprise pricing rose 18% in July 2025 for Acme Corp. Enterprise churn reached 4.2%.
Enterprise contracts moved to annual terms.
""",
    "churn.md": """# Enterprise churn review

Enterprise churn of 4.2% followed the pricing change at Acme Corp. Enterprise accounts asked
for predictability. Enterprise renewal terms shifted.
""",
    "weather.md": """# Weather log

Sunny in Lisbon. Rain in Oslo. Windy in Chicago.
""",
}


async def _ingest_all(root, settings):
    source = await create_local_source(root)
    pipeline = IngestionPipeline(settings=settings, on_ready=None)
    doc_ids = []
    for name, content in DOCS.items():
        path = root / name
        path.write_text(content, encoding="utf-8")
        stat = path.stat()
        async with SessionFactory() as session:
            async with session.begin():
                repos = Repos.from_session(session)
                doc = await repos.documents.ensure_document(
                    source_id=source.id,
                    canonical_uri=uri_from_path(path),
                    rel_path=name,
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
        await pipeline.ingest_document(doc.id)
        doc_ids.append(doc.id)
    return source, doc_ids


async def test_edges_and_collections_are_built_from_real_documents(workspace):
    root, sources, settings = workspace
    source, doc_ids = await _ingest_all(root, settings)
    sources.append(source.id)
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            edge_count = await rebuild_all_edges(repos, settings)
            await rebuild_collections(repos, settings)
    assert edge_count > 0
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        edges = await repos.graph.incident_edges(doc_ids)
        collections = await repos.collections.list()
        membership = await repos.collections.membership_map()
        await session.commit()
    assert edges
    kinds = {edge.kind for edge in edges}
    assert "topic_overlap" in kinds or "semantic" in kinds
    assert collections
    assert len(membership) >= 2
    for collection in collections:
        assert collection.label


async def test_deleting_a_document_removes_incident_edges(workspace):
    root, sources, settings = workspace
    source, doc_ids = await _ingest_all(root, settings)
    sources.append(source.id)
    async with SessionFactory() as session:
        async with session.begin():
            await rebuild_all_edges(Repos.from_session(session), settings)

    handlers = JobHandlers(settings=settings)
    import uuid

    from app.domain.models import JobRecord

    job = JobRecord(
        id=uuid.uuid4(),
        kind="delete_doc",
        payload={"doc_id": str(doc_ids[0])},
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
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        assert await repos.graph.incident_edges([doc_ids[0]]) == []
        assert await repos.documents.get(doc_ids[0]) is None
        index = await get_index()
        assert await index.count(doc_ids[0]) == 0


async def test_graph_endpoint_exposes_backend_nodes(client, workspace):
    root, sources, settings = workspace
    source, doc_ids = await _ingest_all(root, settings)
    sources.append(source.id)
    response = await client.get("/api/graph")
    assert response.status_code == 200
    payload = response.json()
    node_ids = {node["id"] for node in payload["nodes"]}
    for doc_id in doc_ids:
        assert f"doc:{doc_id}" in node_ids
    for edge in payload["edges"]:
        assert edge["source"] in node_ids and edge["target"] in node_ids


async def test_graph_entities_and_enrichment_marker(client, workspace):
    root, sources, settings = workspace
    source, doc_ids = await _ingest_all(root, settings)
    sources.append(source.id)
    from app.kg.service import on_document_ready

    for doc_id in doc_ids:
        await on_document_ready(doc_id)
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            await rebuild_all_edges(repos, settings)

    response = await client.get("/api/graph?include_entities=true")
    assert response.status_code == 200
    payload = response.json()
    entity_nodes = [node for node in payload["nodes"] if node["kind"] == "entity"]
    assert entity_nodes
    assert any(edge["kind"] == "mentions" for edge in payload["edges"])

    detail = await client.get(f"/api/documents/{doc_ids[0]}")
    assert detail.status_code == 200
    assert detail.json()["enriching"] is True

    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            doc = await repos.documents.get(doc_ids[0])
            assert doc is not None
            await repos.documents.set_enriched(doc.id, version=doc.version)

    refreshed = await client.get(f"/api/documents/{doc_ids[0]}")
    assert refreshed.json()["enriching"] is False
