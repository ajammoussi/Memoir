"""Document list and detail endpoints."""

from __future__ import annotations

import uuid
from dataclasses import replace

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from app.api import mappers
from app.api.deps import IndexDep, LLMDep, ReposDep, RuntimeDep, SettingsDep
from app.api.schemas import ChunkView, DocumentDetail, DocumentSummary
from app.domain.errors import NotFound, PathNotAllowed
from app.domain.models import DocHit
from app.retrieval.expand import expand
from app.retrieval.query_graph import fallback_analysis
from app.sources.paths import is_local_uri, path_from_uri, resolve_under_allowed_root

router = APIRouter(tags=["documents"])


@router.get("/documents")
async def list_documents(
    repos: ReposDep, limit: int = Query(default=500, ge=1, le=2000), offset: int = Query(default=0, ge=0)
) -> dict:
    docs = await repos.documents.list_documents(limit=limit, offset=offset)
    memberships = await repos.collections.membership_map()
    labels = await repos.collections.labels()
    total = await repos.documents.count()
    items: list[DocumentSummary] = [
        mappers.document_summary(
            doc,
            collection_id=memberships.get(doc.id),
            collection_label=labels.get(memberships.get(doc.id)) if memberships.get(doc.id) else None,
        )
        for doc in docs
    ]
    return {"items": items, "total": total}


@router.get("/documents/{doc_id}", response_model=DocumentDetail)
async def get_document(
    doc_id: uuid.UUID,
    repos: ReposDep,
    index: IndexDep,
    runtime: RuntimeDep,
    llm: LLMDep,
    settings: SettingsDep,
    chunk_id: uuid.UUID | None = Query(default=None),
) -> DocumentDetail:
    doc = await repos.documents.get(doc_id)
    if doc is None:
        raise NotFound(f"document {doc_id} not found")
    memberships = await repos.collections.membership_map()
    labels = await repos.collections.labels()
    collection_id = memberships.get(doc.id)

    entity_map = await repos.graph.doc_entity_names([doc.id])
    entities = entity_map.get(doc.id, [])

    chunks = await repos.chunks.list_for_doc(doc.id)
    if chunk_id is not None:
        focus = next((chunk for chunk in chunks if chunk.id == chunk_id), None)
        if focus is not None:
            chunks = [
                chunk
                for chunk in chunks
                if abs(chunk.chunk_index - focus.chunk_index) <= 1
            ]
        else:
            chunks = chunks[:5]
    else:
        chunks = chunks[:5]

    analysis = replace(
        fallback_analysis(f"{doc.title} {doc.summary}"),
        entities=tuple(entity["name"] for entity in entities[:6]),
        hop_budget=1,
        needs_related=True,
        parsed=False,
    )
    expansion = await expand(
        f"{doc.title} {doc.summary}".strip() or doc.title,
        analysis,
        [DocHit(doc=doc, score=1.0, chunks=tuple(chunks[:1]))],
        repos=repos,
        index=index,
        runtime=runtime,
        settings=settings,
    )
    actions = await repos.actions.for_doc(doc.id)

    return DocumentDetail(
        document=mappers.document_summary(
            doc,
            collection_id=collection_id,
            collection_label=labels.get(collection_id) if collection_id else None,
        ),
        topics=list(doc.topics),
        entities=entities,
        related=[mappers.related_document(brief) for brief in expansion.related],
        action_items=[mappers.action_view(action) for action in actions],
        chunks=[
            ChunkView(
                id=chunk.id,
                chunk_index=chunk.chunk_index,
                text=chunk.text,
                page_start=chunk.page_start,
                page_end=chunk.page_end,
                section_path=list(chunk.section_path),
                char_start=chunk.char_start,
                char_end=chunk.char_end,
            )
            for chunk in chunks
        ],
        enriching=doc.enriched_version != doc.version,
    )


@router.get("/documents/{doc_id}/file")
async def get_document_file(
    doc_id: uuid.UUID,
    repos: ReposDep,
    settings: SettingsDep,
) -> FileResponse:
    doc = await repos.documents.get(doc_id)
    if doc is None:
        raise NotFound(f"document {doc_id} not found")
    if not is_local_uri(doc.canonical_uri):
        raise NotFound("File preview is only available for local documents")
    try:
        path = resolve_under_allowed_root(
            path_from_uri(doc.canonical_uri),
            [*settings.allowed_roots, *settings.watch_roots],
        )
    except PathNotAllowed as exc:
        raise NotFound("File is outside the allowed storage roots") from exc
    if not path.is_file():
        raise NotFound("Original file is no longer available")
    return FileResponse(
        path,
        media_type=doc.mime_type,
        filename=mappers.file_name_of(doc.rel_path),
        content_disposition_type="inline",
    )


__all__ = ["router"]
