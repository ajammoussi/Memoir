from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.ingestion.embeddings import get_runtime
from app.ingestion.extractors.registry import mime_for, modality_for
from app.ingestion.indexer import get_index
from app.ingestion.pipeline import IngestionPipeline
from app.kg.edges import rebuild_all_edges
from app.retrieval.answer import answer_question
from app.sources.paths import uri_from_path
from tests.conftest import create_local_source
from tests.fakes import FakeLLM

pytestmark = pytest.mark.integration

PRICING = """# Enterprise pricing

## Experiment

Enterprise pricing rose 18% in July 2025. Acme Corp escalated and churn reached 4.2%.
Enterprise buyers care about predictability more than list price.

TODO: send the revised pricing deck to Acme by 2026-01-15.
"""

REPORT = """# Q3 revenue report

## Results

Revenue grew 12% in Q3 2025. Enterprise churn reached 4.2% after the pricing change.
Acme Corp contributed the largest expansion. Revenue per enterprise account increased 18%.
"""


async def _prepare(workspace):
    root, sources, settings = workspace
    source = await create_local_source(root)
    sources.append(source.id)
    (root / "pricing.md").write_text(PRICING, encoding="utf-8")
    (root / "q3.md").write_text(REPORT, encoding="utf-8")
    doc_ids = []
    pipeline = IngestionPipeline(settings=settings, on_ready=None)
    for name in ("pricing.md", "q3.md"):
        path = root / name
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
        result = await pipeline.ingest_document(doc.id)
        assert result.status in {"ready", "partial"}
        doc_ids.append(doc.id)
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            await rebuild_all_edges(repos, settings)
            await repos.jobs.enqueue("rebuild_collections", {}, dedupe_key="collections")
    from app.kg.collections import rebuild_collections

    async with SessionFactory() as session:
        async with session.begin():
            await rebuild_collections(Repos.from_session(session), settings)
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
    return source, doc_ids


async def test_answer_has_valid_citations_related_docs_and_graph(workspace, monkeypatch):
    _, _, settings = workspace
    monkeypatch.setattr(settings, "gliner_enabled", False)
    source, doc_ids = await _prepare(workspace)
    llm = FakeLLM(answer="Acme churn reached 4.2% after the pricing change [S1].")
    index = await get_index()
    runtime = await get_runtime()
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        result = await answer_question(
            "How does the pricing experiment relate to the Q3 revenue report?",
            repos=repos,
            index=index,
            runtime=runtime,
            llm=llm,
            settings=settings,
            session_id="test-session",
        )
        await session.commit()

    assert result.answer
    assert result.citations, "expected at least one citation"
    assert all(citation.id.startswith("S") for citation in result.citations)
    assert result.related, "expected at least one related document"
    assert result.related[0].bridge, "relation briefs must explain the connection"
    assert result.graph.highlight_doc_ids
    assert set(result.graph.highlight_doc_ids) & set(doc_ids)
    assert result.confidence.label in {"low", "medium", "high"}
    assert 0.0 <= result.confidence.score <= 1.0


async def test_history_survives_and_keeps_citations(workspace, monkeypatch):
    _, _, settings = workspace
    monkeypatch.setattr(settings, "gliner_enabled", False)
    await _prepare(workspace)
    llm = FakeLLM(answer="Revenue grew 12% in Q3 [S1].")
    index = await get_index()
    runtime = await get_runtime()
    session_key = f"history-{__import__('uuid').uuid4().hex[:8]}"
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        await answer_question(
            "What was Q3 revenue growth?",
            repos=repos,
            index=index,
            runtime=runtime,
            llm=llm,
            settings=settings,
            session_id=session_key,
        )
        await session.commit()
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        history = await repos.chat.history(session_key, last_n=10)
        await session.commit()
    assert len(history) == 2
    assert history[0].role == "user"
    assert history[1].role == "assistant"
    assert history[1].citations
    assert history[1].confidence
    assert history[0].content


async def test_empty_workspace_answers_without_llm(workspace):
    _, sources, settings = workspace
    llm = FakeLLM()
    index = await get_index()
    runtime = await get_runtime()
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        repos.documents.count = _zero  # type: ignore[assignment]
        result = await answer_question(
            "anything?",
            repos=repos,
            index=index,
            runtime=runtime,
            llm=llm,
            settings=settings,
            session_id="empty-session",
        )
        await session.commit()
    assert result.confidence.score == 0.0
    assert "No documents" in result.answer
    assert llm.calls == []


async def _zero(*args, **kwargs) -> int:
    return 0
