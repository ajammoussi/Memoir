"""Administrative maintenance endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import ReposDep
from app.api.schemas import JobIdResponse, JobIdsResponse, RebuildEdgesRequest, ReindexRequest
from app.domain.enums import DocStatus, JobKind

router = APIRouter(tags=["admin"])


@router.post("/admin/reindex", response_model=JobIdsResponse)
async def reindex(request: ReindexRequest, repos: ReposDep) -> JobIdsResponse:
    doc_ids = request.doc_ids
    if not doc_ids:
        docs = await repos.documents.list_documents(
            limit=10_000, statuses=[DocStatus.READY, DocStatus.PARTIAL, DocStatus.FAILED]
        )
        doc_ids = [doc.id for doc in docs]
    job_ids = []
    for doc_id in doc_ids:
        job_ids.append(
            await repos.jobs.enqueue(
                JobKind.REINDEX_DOC,
                {"doc_id": str(doc_id)},
                dedupe_key=f"reindex:{doc_id}",
                priority=2,
            )
        )
    return JobIdsResponse(job_ids=job_ids)


@router.post("/admin/rebuild-edges", response_model=JobIdResponse)
async def rebuild_edges(request: RebuildEdgesRequest, repos: ReposDep) -> JobIdResponse:
    if request.doc_ids:
        payload = {"doc_ids": [str(doc_id) for doc_id in request.doc_ids]}
        dedupe = "edges:batch:" + ",".join(sorted(str(doc_id) for doc_id in request.doc_ids))[:200]
    else:
        payload = {"all": True}
        dedupe = "edges:all"
    job_id = await repos.jobs.enqueue(
        JobKind.REBUILD_EDGES, payload, dedupe_key=dedupe, priority=1
    )
    return JobIdResponse(job_id=job_id)


@router.post("/admin/reconcile-vectors", response_model=JobIdResponse)
async def reconcile_vectors(repos: ReposDep) -> JobIdResponse:
    job_id = await repos.jobs.enqueue(
        JobKind.RECONCILE_VECTORS, {}, dedupe_key="reconcile:vectors", priority=1
    )
    return JobIdResponse(job_id=job_id)


@router.post("/admin/gc-cache", response_model=JobIdResponse)
async def gc_cache(repos: ReposDep) -> JobIdResponse:
    job_id = await repos.jobs.enqueue(JobKind.GC_CACHE, {}, dedupe_key="gc:cache", priority=0)
    return JobIdResponse(job_id=job_id)


__all__ = ["router"]
