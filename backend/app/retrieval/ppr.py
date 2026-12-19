"""Personalized PageRank over a bounded document subgraph."""

from __future__ import annotations

import uuid
from collections import defaultdict

import networkx as nx

from app.domain.models import EdgeRecord


def build_graph(edges: list[EdgeRecord]) -> nx.Graph:
    graph = nx.Graph()
    weights: dict[tuple[uuid.UUID, uuid.UUID], float] = defaultdict(float)
    for edge in edges:
        key = (edge.src_doc_id, edge.dst_doc_id)
        weights[key] += edge.score
    for (left, right), weight in weights.items():
        graph.add_edge(left, right, weight=min(1.0, weight))
    return graph


def personalized_pagerank(
    edges: list[EdgeRecord],
    seeds: dict[uuid.UUID, float],
    *,
    alpha: float = 0.85,
    max_nodes: int = 200,
) -> dict[uuid.UUID, float]:
    if not seeds:
        return {}
    graph = build_graph(edges)
    incident: dict[uuid.UUID, float] = defaultdict(float)
    for edge in edges:
        if edge.src_doc_id in seeds:
            incident[edge.dst_doc_id] += edge.score
        if edge.dst_doc_id in seeds:
            incident[edge.src_doc_id] += edge.score
    allowed = set(seeds)
    for doc_id, _score in sorted(incident.items(), key=lambda item: (-item[1], str(item[0]))):
        if doc_id in allowed:
            continue
        if len(allowed) >= max_nodes:
            break
        allowed.add(doc_id)
    subgraph = graph.subgraph(allowed).copy()
    personalization = {node: 0.0 for node in subgraph.nodes}
    for doc_id, weight in seeds.items():
        if doc_id in personalization:
            personalization[doc_id] = max(weight, 1e-6)
    for node in subgraph.nodes:
        personalization.setdefault(node, 1e-6)
    total = sum(personalization.values()) or 1.0
    personalization = {node: value / total for node, value in personalization.items()}
    try:
        scores = nx.pagerank(
            subgraph,
            alpha=alpha,
            personalization=personalization,
            weight="weight",
            max_iter=100,
            tol=1e-6,
        )
    except nx.PowerIterationFailedConvergence:
        scores = nx.pagerank(
            subgraph,
            alpha=alpha,
            personalization=personalization,
            weight="weight",
            max_iter=300,
        )
    return {doc_id: float(score) for doc_id, score in scores.items()}


def rank_related(
    scores: dict[uuid.UUID, float],
    seeds: dict[uuid.UUID, float],
    *,
    top_n: int = 5,
    threshold: float = 1e-4,
) -> list[tuple[uuid.UUID, float]]:
    candidates = [
        (doc_id, score)
        for doc_id, score in scores.items()
        if doc_id not in seeds and score >= threshold
    ]
    candidates.sort(key=lambda item: (-item[1], str(item[0])))
    return candidates[:top_n]


def normalize_scores(scores: dict[uuid.UUID, float]) -> dict[uuid.UUID, float]:
    if not scores:
        return {}
    peak = max(scores.values()) or 1.0
    return {doc_id: score / peak for doc_id, score in scores.items()}


__all__ = ["build_graph", "normalize_scores", "personalized_pagerank", "rank_related"]
