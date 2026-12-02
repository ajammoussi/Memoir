"""Source configuration and manual ingest endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query

from app.api import mappers
from app.api.deps import ReposDep, SettingsDep
from app.api.schemas import (
    IngestRequest,
    IngestResponse,
    JobIdResponse,
    SourceCreate,
    SourceCreated,
    SourcePatch,
    SourceView,
)
from app.domain.enums import JobKind, SourceKind
from app.domain.errors import NotFound, PathNotAllowed, ValidationError
from app.ingestion.extractors.registry import is_supported, mime_for, modality_for
from app.sources.cloud.links import parse_link
from app.sources.paths import is_local_uri, path_from_uri, resolve_under_allowed_root, uri_from_path

router = APIRouter(tags=["sources"])


def _allowed_roots(settings) -> list:
    return [*settings.allowed_roots, *settings.watch_roots]


def _local_source_from_uri(uri: str, settings) -> tuple[str, str, bool]:
    if is_local_uri(uri):
        path = path_from_uri(uri)
    else:
        path = resolve_under_allowed_root(uri, _allowed_roots(settings))
    path = resolve_under_allowed_root(path, _allowed_roots(settings))
    return uri_from_path(path), path.name or path.as_posix(), path.is_file()


@router.post("/sources", response_model=SourceCreated)
async def create_source(
    request: SourceCreate, repos: ReposDep, settings: SettingsDep
) -> SourceCreated:
    if request.kind == SourceKind.LOCAL:
        uri, display_name, is_file = _local_source_from_uri(request.uri, settings)
        if is_file:
            path = path_from_uri(uri)
            uri = uri_from_path(path.parent)
            display_name = path.parent.name
            if not is_supported(path):
                raise ValidationError(f"unsupported file type: {path.suffix}")
    else:
        parsed = parse_link(request.uri)
        if parsed is None:
            raise ValidationError("unsupported share link; expected a Google Drive or OneDrive URL")
        uri = request.uri
        display_name = request.display_name or parsed.resource_id[:40]
    source = await repos.sources.create(
        kind=request.kind,
        uri=uri,
        display_name=request.display_name or display_name,
        recursive=request.recursive,
        include_globs=request.include_globs,
        exclude_globs=request.exclude_globs,
    )
    job_id = await repos.jobs.enqueue(
        JobKind.RECONCILE_SOURCE,
        {"source_id": str(source.id)},
        dedupe_key=f"reconcile:{source.id}",
        priority=5,
    )
    return SourceCreated(source=mappers.source_view(source), job_id=job_id)


@router.get("/sources", response_model=dict)
async def list_sources(repos: ReposDep) -> dict:
    sources = await repos.sources.list()
    return {"items": [mappers.source_view(source) for source in sources]}


@router.patch("/sources/{source_id}", response_model=SourceView)
async def patch_source(source_id: uuid.UUID, request: SourcePatch, repos: ReposDep) -> SourceView:
    source = await repos.sources.get(source_id)
    if source is None:
        raise NotFound(f"source {source_id} not found")
    updated = await repos.sources.update(
        source_id, enabled=request.enabled, recursive=request.recursive
    )
    assert updated is not None
    if request.enabled:
        await repos.jobs.enqueue(
            JobKind.RECONCILE_SOURCE,
            {"source_id": str(source_id)},
            dedupe_key=f"reconcile:{source_id}",
            priority=5,
        )
    return mappers.source_view(updated)


@router.delete("/sources/{source_id}")
async def delete_source(
    source_id: uuid.UUID,
    repos: ReposDep,
    delete_documents: bool = Query(default=False),
) -> dict:
    source = await repos.sources.get(source_id)
    if source is None:
        raise NotFound(f"source {source_id} not found")
    await repos.sources.update(source_id, enabled=False)
    if not delete_documents:
        return {"status": "disabled"}
    doc_ids = await repos.documents.list_ids_for_source(source_id)
    job_ids = []
    for doc_id in doc_ids:
        job_ids.append(
            await repos.jobs.enqueue(
                JobKind.DELETE_DOC,
                {"doc_id": str(doc_id), "cleanup_source": str(source_id)},
                dedupe_key=f"delete:{doc_id}",
            )
        )
    return {"status": "deleting", "job_ids": [str(job_id) for job_id in job_ids]}


@router.post("/sources/{source_id}/reconcile", response_model=JobIdResponse)
async def reconcile(source_id: uuid.UUID, repos: ReposDep) -> JobIdResponse:
    source = await repos.sources.get(source_id)
    if source is None:
        raise NotFound(f"source {source_id} not found")
    job_id = await repos.jobs.enqueue(
        JobKind.RECONCILE_SOURCE,
        {"source_id": str(source_id)},
        dedupe_key=f"reconcile:{source_id}",
        priority=5,
    )
    return JobIdResponse(job_id=job_id)


@router.post("/ingest", response_model=IngestResponse)
async def ingest(request: IngestRequest, repos: ReposDep, settings: SettingsDep) -> IngestResponse:
    try:
        resolved = resolve_under_allowed_root(
            path_from_uri(request.path) if is_local_uri(request.path) else request.path,
            _allowed_roots(settings),
        )
    except PathNotAllowed as exc:
        raise exc
    if not resolved.exists():
        raise NotFound(f"path not found: {resolved}")
    if resolved.is_file():
        if not is_supported(resolved):
            raise ValidationError(f"unsupported file type: {resolved.suffix}")
        stat = resolved.stat()
        source = await repos.sources.create(
            kind=SourceKind.UPLOAD,
            uri=uri_from_path(resolved.parent),
            display_name=resolved.parent.name,
            recursive=False,
        )
        doc = await repos.documents.ensure_document(
            source_id=source.id,
            canonical_uri=uri_from_path(resolved),
            rel_path=resolved.name,
            title=resolved.stem,
            mime_type=mime_for(resolved),
            modality=modality_for(resolved),
            size_bytes=stat.st_size,
            file_mtime=None,
            raw_hash=None,
            parser_version=settings.parser_version,
            embedding_model=settings.embedding_model,
            embedding_version=settings.embedding_version,
        )
        job_id = await repos.jobs.enqueue(
            JobKind.INGEST_FILE, {"doc_id": str(doc.id)}, dedupe_key=f"ingest:{doc.id}"
        )
        return IngestResponse(job_id=job_id, source_id=source.id)
    source = await repos.sources.create(
        kind=SourceKind.LOCAL,
        uri=uri_from_path(resolved),
        display_name=resolved.name,
        recursive=request.recursive,
    )
    job_id = await repos.jobs.enqueue(
        JobKind.RECONCILE_SOURCE,
        {"source_id": str(source.id)},
        dedupe_key=f"reconcile:{source.id}",
        priority=5,
    )
    return IngestResponse(job_id=job_id, source_id=source.id)


__all__ = ["router"]
