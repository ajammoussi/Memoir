"""Theme/collection detection with Louvain communities over the document graph."""

from __future__ import annotations

import logging
import uuid
from collections import Counter

import networkx as nx

from app.db.repositories import Repos
from app.domain.enums import DocStatus
from app.settings import Settings

log = logging.getLogger("memoir.collections")

ALGORITHM = "louvain_v1"
RESOLUTION = 1.0
SEED = 42


LABEL_STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "into", "over", "under", "about",
    "their", "there", "these", "those", "will", "have", "has", "are", "was", "were", "not",
    "document", "documents", "workspace", "review", "notes",
}


def _label_tokens(topics: Counter[str]) -> list[str]:
    """Token-level frequency: bigrams like 'enterprise pricing' still yield 'enterprise'."""
    tokens: Counter[str] = Counter()
    for phrase, count in topics.items():
        for token in str(phrase).lower().split():
            token = token.strip(".,:;()[]")
            if len(token) < 4 or token.isdigit() or token in LABEL_STOPWORDS:
                continue
            tokens[token] += count
    ordered = [token for token, _ in tokens.most_common()]
    chosen: list[str] = []
    for token in ordered:
        if any(token in other or other in token for other in chosen):
            continue
        chosen.append(token)
        if len(chosen) == 2:
            break
    return chosen


def _label_from(topics: list[str], entities: list[str], index: int) -> str:
    if len(topics) >= 2:
        return f"{topics[0]} / {topics[1]}"
    if topics:
        return topics[0]
    if entities:
        return entities[0]
    return f"theme {index + 1}"


def _summary_from(topics: list[str], entities: list[str], doc_count: int) -> str:
    parts = []
    if topics:
        parts.append("Topics: " + ", ".join(topics[:4]))
    if entities:
        parts.append("Key entities: " + ", ".join(entities[:4]))
    scope = f"{doc_count} document{'s' if doc_count != 1 else ''}"
    body = "; ".join(parts)
    return f"{scope}: {body}." if body else f"{scope} with no shared topics yet."


async def rebuild_collections(repos: Repos, settings: Settings) -> int:
    docs = await repos.documents.list_documents(
        limit=10_000, statuses=[DocStatus.READY, DocStatus.PARTIAL]
    )
    if not docs:
        await repos.collections.replace_all([], {})
        return 0
    edges = await repos.graph.all_edges(limit=20_000)
    graph = nx.Graph()
    for doc in docs:
        graph.add_node(doc.id)
    for edge in edges:
        if not graph.has_node(edge.src_doc_id) or not graph.has_node(edge.dst_doc_id):
            continue
        weight = graph.get_edge_data(edge.src_doc_id, edge.dst_doc_id, {}).get("weight", 0.0)
        graph.add_edge(
            edge.src_doc_id, edge.dst_doc_id, weight=min(1.0, weight + edge.score)
        )
    communities = [
        set(group)
        for group in nx.community.louvain_communities(
            graph, weight="weight", resolution=RESOLUTION, seed=SEED
        )
        if len(group) >= 2
    ]
    assigned = set().union(*communities) if communities else set()
    leftovers = [doc.id for doc in docs if doc.id not in assigned]
    for doc_id in leftovers:
        neighbors = sorted(
            graph[doc_id].items() if doc_id in graph else [],
            key=lambda item: (-item[1].get("weight", 0.0), str(item[0])),
        )
        placed = False
        for neighbor_id, _data in neighbors:
            for index, group in enumerate(communities):
                if neighbor_id in group:
                    communities[index].add(doc_id)
                    placed = True
                    break
            if placed:
                break
    if not communities:
        communities = [set(graph.nodes)] if graph.nodes else []

    doc_by_id = {doc.id: doc for doc in docs}
    entity_map = await repos.graph.doc_entity_names([doc.id for doc in docs])
    collections: list[dict] = []
    memberships: dict[uuid.UUID, uuid.UUID] = {}
    for index, group in enumerate(communities):
        topics: Counter[str] = Counter()
        entities: Counter[str] = Counter()
        for doc_id in group:
            doc = doc_by_id.get(doc_id)
            if doc is None:
                continue
            topics.update(t for t in doc.topics if t)
            for item in entity_map.get(doc_id, []):
                entities[item["name"]] += 1
        label_tokens = _label_tokens(topics)
        top_topics = [topic for topic, _ in topics.most_common(6)]
        top_entities = [name for name, _ in entities.most_common(3)]
        collection_id = uuid.uuid4()
        collections.append(
            {
                "id": collection_id,
                "label": _label_from(label_tokens, top_entities, index),
                "summary": _summary_from(top_topics, top_entities, len(group)),
                "algorithm": ALGORITHM,
            }
        )
        for doc_id in group:
            memberships[doc_id] = collection_id
    await repos.collections.replace_all(collections, memberships)
    log.info("rebuilt %s collections covering %s docs", len(collections), len(memberships))
    return len(collections)


async def collection_facets(repos: Repos, collection_id: uuid.UUID) -> tuple[list[str], list[dict]]:
    doc_ids = await repos.collections.doc_ids(collection_id)
    if not doc_ids:
        return [], []
    docs = [
        doc
        for doc in await repos.documents.list_documents(limit=10_000, include_deleted=False)
        if doc.id in set(doc_ids)
    ]
    topics = Counter[str]()
    for doc in docs:
        topics.update(t for t in doc.topics if t)
    entity_map = await repos.graph.doc_entity_names(doc_ids)
    entities: Counter[str] = Counter()
    types: dict[str, str] = {}
    for items in entity_map.values():
        for item in items:
            entities[item["name"]] += 1
            types[item["name"]] = item["type"]
    ordered: list[str] = []
    for token in _label_tokens(topics):
        if token not in ordered:
            ordered.append(token)
    for topic, _ in topics.most_common(12):
        if topic not in ordered and not any(topic in existing for existing in ordered):
            ordered.append(topic)
        if len(ordered) >= 6:
            break
    top_topics = ordered[:6]
    top_entities = [
        {"name": name, "type": types.get(name, "concept")} for name, _ in entities.most_common(6)
    ]
    return top_topics, top_entities


__all__ = ["ALGORITHM", "collection_facets", "rebuild_collections"]
