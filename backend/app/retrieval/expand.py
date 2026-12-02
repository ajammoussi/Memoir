"""Graph expansion: seeds, PPR, related-document briefs with evidence."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field

from app.db.repositories import Repos
from app.domain.enums import EdgeKind, Intent
from app.domain.models import (
    ChunkHit,
    DocHit,
    EdgeRecord,
    Evidence,
    QueryAnalysis,
    RelationBrief,
)
from app.ingestion.embeddings import ModelRuntime
from app.ingestion.indexer import ChunkIndex
from app.retrieval.hybrid import retrieve_in_docs
from app.retrieval.ppr import personalized_pagerank, rank_related
from app.retrieval.rerank import rerank
from app.settings import Settings

log = logging.getLogger("memoir.expand")

MAX_SEEDS = 8
MAX_NODES = 200
RELATED_TOP_N = 5
RELATED_EVIDENCE = 2


@dataclass
class Expansion:
    related: list[RelationBrief] = field(default_factory=list)
    edges: list[EdgeRecord] = field(default_factory=list)
    seed_scores: dict[uuid.UUID, float] = field(default_factory=dict)
    entity_names: tuple[str, ...] = ()


def _bridge(
    kinds: dict[str, tuple[float, dict]], shared_entities: list[dict], shared_topics: list[str]
) -> str:
    fragments: list[str] = []
    if shared_entities:
        first = shared_entities[0]
        fragment = f'shares the {first.get("type", "entity")} "{first.get("name", "")}"'
        if len(shared_entities) > 1:
            fragment += f" and {len(shared_entities) - 1} other entities"
        fragments.append(fragment)
    if shared_topics:
        fragments.append(f'covers the topic "{shared_topics[0]}"')
    if EdgeKind.SEMANTIC in kinds:
        fragments.append(f"is semantically close (cosine {kinds[EdgeKind.SEMANTIC][0]:.2f})")
    if EdgeKind.EXPLICIT_LINK in kinds:
        text = kinds[EdgeKind.EXPLICIT_LINK][1].get("text", "")
        fragments.append(f"links here: {text!r}" if text else "is explicitly referenced")
    if EdgeKind.SAME_SOURCE in kinds:
        folder = kinds[EdgeKind.SAME_SOURCE][1].get("folder", "")
        if folder:
            fragments.append(f'is in the same folder "{folder}"')
    if not fragments:
        return "is related through the workspace graph"
    joined = ", ".join(fragments[:-1]) + (" and " if len(fragments) > 1 else "") + fragments[-1]
    scores = []
    if EdgeKind.ENTITY_OVERLAP in kinds:
        scores.append(f"entity overlap {kinds[EdgeKind.ENTITY_OVERLAP][0]:.2f}")
    if EdgeKind.TOPIC_OVERLAP in kinds:
        scores.append(f"topic overlap {kinds[EdgeKind.TOPIC_OVERLAP][0]:.2f}")
    if scores:
        joined += f" ({', '.join(scores)})"
    return joined


def _usefulness(kinds: set[str], intent: str) -> str:
    if intent == Intent.COMPARE and EdgeKind.ENTITY_OVERLAP in kinds:
        return "may explain the trade-off or disagreement"
    if EdgeKind.EXPLICIT_LINK in kinds:
        return "is explicitly referenced by the matching document"
    if EdgeKind.ENTITY_OVERLAP in kinds:
        return "discusses the same entities and may add detail or context"
    if EdgeKind.TOPIC_OVERLAP in kinds:
        return "covers the same topic from another angle"
    if EdgeKind.SEMANTIC in kinds:
        return "covers a similar theme"
    return "sits next to the matching documents in the workspace"


def _evidence_payload(hit: ChunkHit) -> tuple[str, int, int]:
    text = hit.chunk.text
    quote = text[:400].strip()
    return quote, 0, min(len(quote), len(text))


async def expand(
    query: str,
    analysis: QueryAnalysis,
    doc_hits: list[DocHit],
    *,
    repos: Repos,
    index: ChunkIndex,
    runtime: ModelRuntime,
    settings: Settings,
) -> Expansion:
    seeds: dict[uuid.UUID, float] = {}
    for rank, hit in enumerate(doc_hits[:MAX_SEEDS]):
        seeds[hit.doc.id] = max(seeds.get(hit.doc.id, 0.0), 1.0 / (rank + 1))

    entity_names: tuple[str, ...] = ()
    if analysis.entities:
        entities = await repos.graph.entities_for_query(list(analysis.entities))
        if entities:
            doc_ids = await repos.graph.doc_ids_for_entities([entity.id for entity in entities])
            top_score = max(seeds.values(), default=1.0)
            for doc_id in doc_ids:
                seeds[doc_id] = max(seeds.get(doc_id, 0.0), 0.5 * top_score)
            entity_names = tuple(entity.canonical_name for entity in entities)

    if not seeds or not analysis.needs_related:
        return Expansion(seed_scores=seeds, entity_names=entity_names)

    seed_ids = list(seeds)
    edges = await repos.graph.incident_edges(seed_ids, limit=2000)
    if analysis.hop_budget >= 2:
        reachable = {edge.other(doc_id) for edge in edges for doc_id in seed_ids if doc_id in (edge.src_doc_id, edge.dst_doc_id)}
        reachable |= set(seed_ids)
        edges = await repos.graph.subgraph_edges(list(reachable), limit=4000)

    scores = personalized_pagerank(edges, seeds, max_nodes=MAX_NODES)
    ranked = rank_related(scores, seeds, top_n=RELATED_TOP_N * 3)
    if not ranked and doc_hits:
        # Small workspace: every document is already a retrieval seed. Still surface
        # graph-connected neighbors so the answer can explain the liaison.
        primary = doc_hits[0].doc.id
        best: dict[uuid.UUID, float] = {}
        for edge in edges:
            if primary not in (edge.src_doc_id, edge.dst_doc_id):
                continue
            other = edge.other(primary)
            if other == primary:
                continue
            best[other] = max(best.get(other, 0.0), edge.score)
        ranked = sorted(best.items(), key=lambda item: (-item[1], str(item[0])))[
            :RELATED_TOP_N
        ]
    if not ranked:
        return Expansion(seed_scores=seeds, entity_names=entity_names, edges=edges)

    related_ids = [doc_id for doc_id, _ in ranked]
    docs = await repos.documents.get_many(related_ids)
    briefs: list[RelationBrief] = []
    for doc_id, _score in ranked:
        doc = docs.get(doc_id)
        if doc is None:
            continue
        kinds: dict[str, tuple[float, dict]] = {}
        for edge in edges:
            if doc_id in (edge.src_doc_id, edge.dst_doc_id):
                other = edge.other(doc_id)
                if other not in seeds:
                    continue
                current = kinds.get(edge.kind)
                if current is None or current[0] < edge.score:
                    kinds[edge.kind] = (edge.score, edge.evidence)
        if not kinds:
            continue
        shared_entities: list[dict] = []
        shared_topics: list[str] = []
        for edge in edges:
            if doc_id not in (edge.src_doc_id, edge.dst_doc_id):
                continue
            if edge.kind == EdgeKind.ENTITY_OVERLAP:
                for item in edge.evidence.get("shared_entities", []):
                    if item not in shared_entities:
                        shared_entities.append(item)
            if edge.kind == EdgeKind.TOPIC_OVERLAP:
                for topic in edge.evidence.get("shared_topics", []):
                    if topic not in shared_topics:
                        shared_topics.append(topic)
        evidence_hits = await retrieve_in_docs(
            query,
            [doc_id],
            repos=repos,
            index=index,
            runtime=runtime,
            settings=settings,
            limit=RELATED_EVIDENCE + 1,
        )
        evidence_hits = await rerank(query, evidence_hits, runtime=runtime, top_n=RELATED_EVIDENCE)
        evidence: list[Evidence] = []
        for hit in evidence_hits:
            quote, start, end = _evidence_payload(hit)
            evidence.append(
                Evidence(
                    citation_id="",
                    chunk_id=hit.chunk.id,
                    doc_id=doc_id,
                    doc_title=doc.title,
                    file_name=_file_name(doc.rel_path),
                    section_path=hit.chunk.section_path,
                    page_start=hit.chunk.page_start,
                    quote=quote,
                    rerank_score=hit.score,
                    char_start=start,
                    char_end=end,
                    text=hit.chunk.text,
                )
            )
        briefs.append(
            RelationBrief(
                doc_id=doc_id,
                title=doc.title,
                file_name=_file_name(doc.rel_path),
                summary=doc.summary,
                topics=doc.topics,
                kinds=tuple(sorted(kinds)),
                strength=min(1.0, sum(value[0] for value in kinds.values())),
                shared_entities=tuple(shared_entities[:3]),
                shared_topics=tuple(shared_topics[:3]),
                bridge=_bridge(kinds, shared_entities, shared_topics),
                usefulness=_usefulness(set(kinds), analysis.intent),
                evidence=tuple(evidence),
            )
        )
    return Expansion(
        related=briefs, edges=edges, seed_scores=seeds, entity_names=entity_names
    )


def _file_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


__all__ = ["Expansion", "expand"]
