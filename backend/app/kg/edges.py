"""Document-graph edge construction with typed relations and provenance evidence."""

from __future__ import annotations

import logging
import math
import re
import uuid
from collections import defaultdict

from app.db.repositories import Repos
from app.domain.enums import DocStatus, EdgeKind
from app.domain.models import DocumentRecord, EdgeRecord
from app.ingestion.indexer import get_index
from app.settings import Settings

log = logging.getLogger("memoir.edges")

TOP_K = 8
SEMANTIC_MIN = 0.55
TOPIC_MIN = 0.15
ENTITY_MIN = 0.12
SAME_SOURCE_SCORE = 0.2

LINK_RE = re.compile(r"\[\[([^\]]+)\]\]|\[[^\]]*\]\(([^)\s]+)\)")
ALGORITHMS = {
    EdgeKind.SEMANTIC: "centroid_cosine_v1",
    EdgeKind.TOPIC_OVERLAP: "idf_jaccard_topics_v1",
    EdgeKind.ENTITY_OVERLAP: "idf_jaccard_entities_v1",
    EdgeKind.EXPLICIT_LINK: "explicit_link_v1",
    EdgeKind.SAME_SOURCE: "same_source_v1",
}


def _idf(df: int, total: int) -> float:
    return math.log((total + 1) / (df + 1)) + 1


def _weighted_jaccard(shared: set[str], left: set[str], right: set[str], df: dict[str, int], total: int) -> float:
    shared_weight = sum(_idf(df.get(item, 0), total) for item in shared)
    union = left | right
    union_weight = sum(_idf(df.get(item, 0), total) for item in union) or 1.0
    return shared_weight / union_weight


def _pair(left: uuid.UUID, right: uuid.UUID) -> tuple[uuid.UUID, uuid.UUID]:
    return (left, right) if left < right else (right, left)


async def _load_state(repos: Repos):
    docs = await repos.documents.list_documents(
        limit=10_000, statuses=[DocStatus.READY, DocStatus.PARTIAL]
    )
    doc_ids = [doc.id for doc in docs]
    entity_map = await repos.graph.doc_entity_names(doc_ids) if doc_ids else {}
    chunk_texts = await repos.chunks.texts_for_docs(doc_ids) if doc_ids else {}
    return docs, entity_map, chunk_texts


def _topic_edges(docs: list[DocumentRecord], *, scores: dict[tuple[uuid.UUID, uuid.UUID], dict]) -> None:
    total = len(docs)
    postings: dict[str, list[uuid.UUID]] = defaultdict(list)
    doc_topics: dict[uuid.UUID, set[str]] = {}
    for doc in docs:
        topics = {t.lower() for t in doc.topics if t}
        doc_topics[doc.id] = topics
        for topic in topics:
            postings[topic].append(doc.id)
    df = {topic: len(ids) for topic, ids in postings.items()}
    candidates: dict[tuple[uuid.UUID, uuid.UUID], set[str]] = defaultdict(set)
    for topic, ids in postings.items():
        for i, left in enumerate(ids):
            for right in ids[i + 1 :]:
                candidates[_pair(left, right)].add(topic)
    for pair, shared in candidates.items():
        left, right = pair
        score = _weighted_jaccard(shared, doc_topics[left], doc_topics[right], df, total)
        if score < TOPIC_MIN:
            continue
        bucket = scores.setdefault(pair, {})
        bucket[EdgeKind.TOPIC_OVERLAP] = (
            score,
            {"shared_topics": sorted(shared), "score": round(score, 4)},
        )


def _entity_edges(
    docs: list[DocumentRecord],
    entity_map: dict[uuid.UUID, list[dict]],
    *,
    scores: dict[tuple[uuid.UUID, uuid.UUID], dict],
) -> None:
    total = len(docs)
    postings: dict[uuid.UUID, list[uuid.UUID]] = defaultdict(list)
    names: dict[uuid.UUID, str] = {}
    doc_entities: dict[uuid.UUID, set[uuid.UUID]] = {}
    for doc in docs:
        items = entity_map.get(doc.id, [])
        ids = {item["entity_id"] for item in items}
        doc_entities[doc.id] = ids
        for item in items:
            postings[item["entity_id"]].append(doc.id)
            names[item["entity_id"]] = item["name"]
    df = {entity_id: len(ids) for entity_id, ids in postings.items()}
    candidates: dict[tuple[uuid.UUID, uuid.UUID], set[uuid.UUID]] = defaultdict(set)
    for entity_id, ids in postings.items():
        for i, left in enumerate(ids):
            for right in ids[i + 1 :]:
                candidates[_pair(left, right)].add(entity_id)
    for pair, shared in candidates.items():
        left, right = pair
        score = _weighted_jaccard(
            {str(e) for e in shared}, {str(e) for e in doc_entities[left]}, {str(e) for e in doc_entities[right]}, {str(k): v for k, v in df.items()}, total
        )
        if score < ENTITY_MIN:
            continue
        bucket = scores.setdefault(pair, {})
        bucket[EdgeKind.ENTITY_OVERLAP] = (
            score,
            {
                "shared_entities": [
                    {"id": str(e), "name": names.get(e, ""), "idf": round(_idf(df.get(e, 0), total), 3)}
                    for e in sorted(shared, key=lambda x: df.get(x, 0))
                ],
                "score": round(score, 4),
            },
        )


def _link_edges(
    docs: list[DocumentRecord],
    chunk_texts: dict[uuid.UUID, list[str]],
    *,
    scores: dict[tuple[uuid.UUID, uuid.UUID], dict],
) -> None:
    by_basename: dict[str, uuid.UUID] = {}
    by_title: dict[str, uuid.UUID] = {}
    for doc in docs:
        base = doc.rel_path.replace("\\", "/").rsplit("/", 1)[-1].casefold()
        by_basename.setdefault(base, doc.id)
        by_basename.setdefault(base.rsplit(".", 1)[0], doc.id)
        by_title.setdefault(doc.title.casefold(), doc.id)
    for doc in docs:
        for text in chunk_texts.get(doc.id, []):
            for match in LINK_RE.finditer(text):
                target = (match.group(1) or match.group(2) or "").strip()
                if not target:
                    continue
                key = target.replace("\\", "/").rsplit("/", 1)[-1].casefold()
                target_id = (
                    by_basename.get(key)
                    or by_basename.get(key.rsplit(".", 1)[0])
                    or by_title.get(key)
                )
                if target_id is None or target_id == doc.id:
                    continue
                snippet = " ".join(match.group(0).split())[:160]
                bucket = scores.setdefault(_pair(doc.id, target_id), {})
                existing = bucket.get(EdgeKind.EXPLICIT_LINK)
                if existing is None or existing[0] < 1.0:
                    bucket[EdgeKind.EXPLICIT_LINK] = (
                        1.0,
                        {"text": snippet[:200], "char_start": match.start(), "doc_id": str(doc.id)},
                    )


async def _semantic_edges(
    docs: list[DocumentRecord],
    *,
    scores: dict[tuple[uuid.UUID, uuid.UUID], dict],
    settings: Settings,
) -> None:
    try:
        index = await get_index()
    except Exception as exc:
        log.warning("index unavailable for semantic edges: %s", exc)
        return
    for doc in docs:
        try:
            neighbors = await index.centroid_neighbors(doc.id, limit=12)
        except Exception as exc:
            log.warning("centroid query failed for %s: %s", doc.id, exc)
            break
        for other_id, score in neighbors:
            if score < SEMANTIC_MIN:
                continue
            bucket = scores.setdefault(_pair(doc.id, other_id), {})
            existing = bucket.get(EdgeKind.SEMANTIC)
            if existing is None or existing[0] < score:
                bucket[EdgeKind.SEMANTIC] = (score, {"cosine": round(score, 4)})


def _same_source_edges(
    docs: list[DocumentRecord],
    *,
    scores: dict[tuple[uuid.UUID, uuid.UUID], dict],
) -> None:
    groups: dict[tuple[uuid.UUID, str], list[DocumentRecord]] = defaultdict(list)
    for doc in docs:
        parent = doc.rel_path.replace("\\", "/").rsplit("/", 1)[0] if "/" in doc.rel_path.replace("\\", "/") else ""
        groups[(doc.source_id, parent)].append(doc)
    for (source_id, folder), members in groups.items():
        if len(members) < 2:
            continue
        ordered = sorted(members, key=lambda d: (d.rel_path.casefold(), str(d.id)))
        for doc in ordered:
            ranked = []
            for other in ordered:
                if other.id == doc.id:
                    continue
                pair = _pair(doc.id, other.id)
                best = max((entry[0] for entry in scores.get(pair, {}).values()), default=0.0)
                ranked.append((best, other.rel_path.casefold(), other.id))
            ranked.sort(key=lambda item: (-item[0], item[1], str(item[2])))
            for _, _, other_id in ranked[:TOP_K]:
                bucket = scores.setdefault(_pair(doc.id, other_id), {})
                bucket.setdefault(
                    EdgeKind.SAME_SOURCE,
                    (SAME_SOURCE_SCORE, {"folder": folder, "source_id": str(source_id)}),
                )


def _prune_and_build(
    docs: list[DocumentRecord], scores: dict[tuple[uuid.UUID, uuid.UUID], dict]
) -> list[EdgeRecord]:
    title_by_id = {doc.id: doc.rel_path for doc in docs}
    per_doc: dict[tuple[uuid.UUID, str], list[tuple[float, uuid.UUID, str, dict]]] = defaultdict(list)
    for (left, right), kinds in scores.items():
        for kind, (score, evidence) in kinds.items():
            for doc_id, other in ((left, right), (right, left)):
                per_doc[(doc_id, kind)].append((score, other, kind, evidence))
    edges: list[EdgeRecord] = []
    seen: set[tuple[uuid.UUID, uuid.UUID, str]] = set()
    for (doc_id, _kind), items in per_doc.items():
        items.sort(key=lambda item: (-item[0], str(item[1])))
        for score, other, kind_name, evidence in items[:TOP_K]:
            left, right = _pair(doc_id, other)
            key = (left, right, kind_name)
            if key in seen:
                continue
            seen.add(key)
            edges.append(
                EdgeRecord(
                    src_doc_id=left,
                    dst_doc_id=right,
                    kind=kind_name,
                    score=round(score, 4),
                    evidence={**evidence, "doc": title_by_id.get(doc_id, "")},
                    algorithm=ALGORITHMS[EdgeKind(kind_name)],
                )
            )
    return edges


async def _compute_edges(repos: Repos, settings: Settings) -> list[EdgeRecord]:
    docs, entity_map, chunk_texts = await _load_state(repos)
    if len(docs) < 1:
        return []
    scores: dict[tuple[uuid.UUID, uuid.UUID], dict] = {}
    _topic_edges(docs, scores=scores)
    _entity_edges(docs, entity_map, scores=scores)
    _link_edges(docs, chunk_texts, scores=scores)
    await _semantic_edges(docs, scores=scores, settings=settings)
    _same_source_edges(docs, scores=scores)
    return _prune_and_build(docs, scores)


async def rebuild_all_edges(repos: Repos, settings: Settings) -> int:
    edges = await _compute_edges(repos, settings)
    await repos.graph.clear_edges()
    await repos.graph.insert_edges(edges)
    log.info("rebuilt %s document edges", len(edges))
    return len(edges)


async def rebuild_doc_edges(repos: Repos, doc_id: uuid.UUID, settings: Settings) -> int:
    edges = [edge for edge in await _compute_edges(repos, settings) if doc_id in (edge.src_doc_id, edge.dst_doc_id)]
    await repos.graph.replace_doc_edges(doc_id, edges)
    log.info("rebuilt %s edges for doc %s", len(edges), doc_id)
    return len(edges)


__all__ = ["rebuild_all_edges", "rebuild_doc_edges"]
