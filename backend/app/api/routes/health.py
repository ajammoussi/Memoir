"""Health, workspace status and event log endpoints."""

from __future__ import annotations

import asyncio

import httpx
from fastapi import APIRouter
from sqlalchemy import func, select

from app.api.deps import ReposDep, SessionDep, SettingsDep
from app.api.schemas import HealthResponse, JobCounts, PipelineEvent, WorkspaceStatus
from app.db.models import WorkerHeartbeat
from app.db.repositories.cache import EventsRepo

router = APIRouter(tags=["health"])


async def _postgres_ok(session) -> bool:
    try:
        await session.execute(select(1))
        return True
    except Exception:
        return False


async def _qdrant_ok(settings) -> bool:
    try:
        from app.ingestion.indexer import get_index

        index = await get_index()
        return await index.ping()
    except Exception:
        return False


async def _ollama_ok(settings) -> bool:
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            response = await client.get(f"{settings.ollama_base_url}/api/tags")
            return response.status_code == 200
    except Exception:
        return False


@router.get("/health", response_model=HealthResponse)
async def health(session: SessionDep, repos: ReposDep, settings: SettingsDep) -> HealthResponse:
    postgres_ok, qdrant_ok, ollama_ok = await asyncio.gather(
        _postgres_ok(session), _qdrant_ok(settings), _ollama_ok(settings)
    )
    last_seen = None
    try:
        last_seen = (
            await session.execute(select(func.max(WorkerHeartbeat.last_seen)))
        ).scalar_one_or_none()
    except Exception:
        last_seen = None
    return HealthResponse(
        status="ok" if postgres_ok and qdrant_ok else "degraded",
        postgres=postgres_ok,
        qdrant=qdrant_ok,
        ollama=ollama_ok,
        worker_last_seen=last_seen.isoformat() if last_seen else None,
        chat_model=settings.ollama_chat_model,
    )


@router.get("/workspace/status", response_model=WorkspaceStatus)
async def workspace_status(session: SessionDep, repos: ReposDep) -> WorkspaceStatus:
    from app.db.models import Chunk

    doc_count = await repos.documents.count()
    chunk_count = int((await session.execute(select(func.count()).select_from(Chunk))).scalar_one())
    doc_revision = await repos.documents.workspace_revision()
    edge_revision = await repos.graph.edge_revision()
    # Job heartbeats change constantly; including them made every poll rebuild the
    # graph and reheat the simulation. Document and edge revisions are the only
    # signals that require a workspace snapshot refresh.
    candidates = [v for v in (doc_revision, edge_revision) if v is not None]
    revision = max(candidates).isoformat() if candidates else "1970-01-01T00:00:00+00:00"
    counts = await repos.jobs.counts()
    last_indexed = None
    if doc_revision is not None:
        last_indexed = doc_revision.isoformat()
    return WorkspaceStatus(
        revision=revision,
        documents=doc_count,
        chunks=chunk_count,
        jobs=JobCounts(
            queued=counts.get("queued", 0),
            running=counts.get("running", 0),
            failed=counts.get("failed", 0),
            succeeded=counts.get("succeeded", 0),
        ),
        last_indexed_at=last_indexed,
    )


@router.get("/events", response_model=dict)
async def events(session: SessionDep, limit: int = 100) -> dict:
    items = await EventsRepo(session).list(limit=min(max(limit, 1), 500))
    return {"items": [PipelineEvent(**item) for item in items]}


__all__ = ["router"]
