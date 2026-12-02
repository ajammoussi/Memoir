"""GraphView assembly shared by /api/graph, /api/search and /api/chat."""

from __future__ import annotations

import uuid
from datetime import datetime

from app.db.repositories import Repos
from app.domain.enums import DocStatus
from app.domain.models import GraphEdge, GraphNode, GraphView, RelationBrief


async def build_graph_view(
    repos: Repos,
    *,
    limit: int = 300,
    focus_doc_id: uuid.UUID | None = None,
    highlight_doc_ids: tuple[uuid.UUID, ...] = (),
    highlight_entity_ids: tuple[uuid.UUID, ...] = (),
    include_entities: bool = False,
    related: tuple[RelationBrief, ...] = (),
) -> GraphView:
    docs = await repos.documents.list_documents(
        limit=10_000, statuses=[DocStatus.READY, DocStatus.PARTIAL]
    )
    degrees = await repos.graph.degrees()
    memberships = await repos.collections.membership_map()
    labels = await repos.collections.labels()
    revision = await repos.graph.edge_revision()

    ordered = sorted(docs, key=lambda doc: (-degrees.get(doc.id, 0), doc.rel_path.casefold()))
    if focus_doc_id is not None:
        ordered.sort(key=lambda doc: (doc.id != focus_doc_id, -degrees.get(doc.id, 0)))
    included = ordered[:limit]
    truncated = len(ordered) > limit
    included_ids = {doc.id for doc in included}

    nodes = [
        GraphNode(
            id=f"doc:{doc.id}",
            kind="document",
            label=_file_name(doc.rel_path),
            doc_id=doc.id,
            modality=doc.modality,
            topics=doc.topics,
            summary=doc.summary,
            collection_id=memberships.get(doc.id),
            collection_label=labels.get(memberships.get(doc.id)) if memberships.get(doc.id) else None,
            degree=degrees.get(doc.id, 0),
            score=1.0 if doc.id in highlight_doc_ids else 0.0,
        )
        for doc in included
    ]
    edges: list[GraphEdge] = []
    for edge in await repos.graph.all_edges(limit=20_000):
        if edge.src_doc_id not in included_ids or edge.dst_doc_id not in included_ids:
            continue
        edges.append(
            GraphEdge(
                source=f"doc:{edge.src_doc_id}",
                target=f"doc:{edge.dst_doc_id}",
                kind=edge.kind,
                weight=round(edge.score, 3),
                label=f"{edge.kind} {edge.score:.2f}",
            )
        )

    if include_entities:
        entity_doc_ids = list(highlight_doc_ids) or list(included_ids)
        entity_map = await repos.graph.doc_entity_names(entity_doc_ids)
        seen: set[uuid.UUID] = set()
        mention_edges: set[tuple[str, str]] = set()
        for doc_id, items in entity_map.items():
            for item in items:
                entity_id = item["entity_id"]
                if entity_id not in seen:
                    seen.add(entity_id)
                    nodes.append(
                        GraphNode(
                            id=f"entity:{entity_id}",
                            kind="entity",
                            label=item["name"],
                            entity_id=entity_id,
                            entity_type=item["type"],
                            degree=item.get("doc_count", 0),
                            score=0.6 if entity_id in highlight_entity_ids else 0.0,
                        )
                    )
                edge_key = (f"doc:{doc_id}", f"entity:{entity_id}")
                if edge_key not in mention_edges:
                    mention_edges.add(edge_key)
                    edges.append(
                        GraphEdge(
                            source=edge_key[0],
                            target=edge_key[1],
                            kind="mentions",
                            weight=1.0,
                            label="mentions",
                        )
                    )

    return GraphView(
        nodes=tuple(nodes),
        edges=tuple(edges),
        revision=revision.isoformat() if isinstance(revision, datetime) else "",
        truncated=truncated,
        highlight_doc_ids=tuple(highlight_doc_ids),
        highlight_entity_ids=tuple(highlight_entity_ids),
    )


def _file_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


__all__ = ["build_graph_view"]
