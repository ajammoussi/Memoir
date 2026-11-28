"""Job inspection and admin maintenance endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query

from app.api import mappers
from app.api.deps import ReposDep
from app.api.schemas import JobView
from app.domain.errors import NotFound

router = APIRouter(tags=["jobs"])


@router.get("/jobs")
async def list_jobs(
    repos: ReposDep,
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=500),
) -> dict:
    jobs = await repos.jobs.list(status=status, limit=limit)
    return {"items": [mappers.job_view(job) for job in jobs]}


@router.get("/jobs/{job_id}", response_model=JobView)
async def get_job(job_id: uuid.UUID, repos: ReposDep) -> JobView:
    job = await repos.jobs.get(job_id)
    if job is None:
        raise NotFound(f"job {job_id} not found")
    return mappers.job_view(job)


__all__ = ["router"]
