"""Theme/collection endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api import mappers
from app.api.deps import ReposDep
from app.api.schemas import CollectionView, DocumentSummary
from app.domain.errors import NotFound
from app.kg.collections import collection_facets

router = APIRouter(tags=["collections"])


@router.get("/collections", response_model=dict)
async def list_collections(repos: ReposDep) -> dict:
    collections = await repos.collections.list()
    items: list[CollectionView] = []
    for record in collections:
        topics, entities = await collection_facets(repos, record.id)
        items.append(mappers.collection_view(record, top_topics=topics, top_entities=entities))
    return {"items": items}


@router.get("/collections/{collection_id}")
async def get_collection(collection_id: uuid.UUID, repos: ReposDep) -> dict:
    record = await repos.collections.get(collection_id)
    if record is None:
        raise NotFound(f"collection {collection_id} not found")
    doc_ids = set(await repos.collections.doc_ids(collection_id))
    docs = [
        doc
        for doc in await repos.documents.list_documents(limit=10_000)
        if doc.id in doc_ids
    ]
    topics, entities = await collection_facets(repos, collection_id)
    count = len(docs)
    collection = mappers.collection_view(
        type(record)(
            id=record.id,
            label=record.label,
            summary=record.summary,
            algorithm=record.algorithm,
            doc_count=count,
        ),
        top_topics=topics,
        top_entities=entities,
    )
    documents: list[DocumentSummary] = [
        mappers.document_summary(doc, collection_id=collection_id, collection_label=record.label)
        for doc in docs
    ]
    return {"collection": collection, "documents": documents}


__all__ = ["router"]
