"""Document graph and entity graph endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query

from app.api import mappers
from app.api.deps import ReposDep
from app.api.schemas import EntityEdge, EntityGraph, EntityNode, GraphView
from app.retrieval.graph_view import build_graph_view

router = APIRouter(tags=["graph"])


@router.get("/graph", response_model=GraphView)
async def graph(
    repos: ReposDep,
    limit: int = Query(default=300, ge=1, le=2000),
    focus_doc_id: uuid.UUID | None = Query(default=None),
    include_entities: bool = Query(default=False),
) -> GraphView:
    view = await build_graph_view(
        repos,
        limit=limit,
        focus_doc_id=focus_doc_id,
        include_entities=include_entities,
    )
    return mappers.graph_view(view)


@router.get("/graph/entities", response_model=EntityGraph)
async def entity_graph(
    repos: ReposDep,
    focus_doc_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> EntityGraph:
    doc_ids = [focus_doc_id] if focus_doc_id else [
        doc.id for doc in await repos.documents.list_documents(limit=limit)
    ]
    entity_map = await repos.graph.doc_entity_names(doc_ids)
    nodes: dict[uuid.UUID, EntityNode] = {}
    edges: list[EntityEdge] = []
    for items in entity_map.values():
        for item in items:
            nodes.setdefault(
                item["entity_id"],
                EntityNode(
                    id=item["entity_id"],
                    label=item["name"],
                    entity_type=item["type"],
                    doc_count=item.get("doc_count", 0),
                ),
            )
    for relation in await repos.graph.relations_for_docs(doc_ids, limit=limit * 4):
        subject = next(
            (item for item in entity_map.get(relation["doc_id"], []) if item["name"] == relation["subject"]),
            None,
        )
        obj = next(
            (item for item in entity_map.get(relation["doc_id"], []) if item["name"] == relation["object"]),
            None,
        )
        if subject is None or obj is None:
            continue
        edges.append(
            EntityEdge(
                source=subject["entity_id"],
                target=obj["entity_id"],
                predicate=relation["predicate"],
                doc_id=relation["doc_id"],
                confidence=relation["confidence"],
            )
        )
    return EntityGraph(nodes=list(nodes.values()), edges=edges)


__all__ = ["router"]
