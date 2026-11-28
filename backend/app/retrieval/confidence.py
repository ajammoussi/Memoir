"""Algorithmic answer confidence from five independent components."""

from __future__ import annotations

from app.domain.enums import ConfidenceLabel
from app.domain.models import (
    ChunkHit,
    CitationReport,
    ClaimReport,
    Confidence,
    ContextPack,
    QueryAnalysis,
    RelationBrief,
)
from app.retrieval.rerank import sigmoid


def compute_confidence(
    *,
    analysis: QueryAnalysis,
    hits: list[ChunkHit],
    related: list[RelationBrief],
    citation_report: CitationReport,
    claim_report: ClaimReport,
    pack: ContextPack,
) -> Confidence:
    top_score = max((hit.score for hit in hits), default=0.0)
    retrieval = sigmoid(top_score) if hits else 0.0

    query_entities = {entity.casefold() for entity in analysis.entities}
    evidence_entities = {name.casefold() for name in pack.evidence_entity_names}
    coverage = (
        len(query_entities & evidence_entities) / len(query_entities) if query_entities else 1.0
    )

    if related:
        graph = min(1.0, len(related) / 3.0) * (sum(item.strength for item in related) / len(related))
    else:
        graph = 0.0

    verification = 0.5 * citation_report.coverage + 0.5 * claim_report.support
    analysis_quality = 1.0 if analysis.parsed else 0.6

    score = (
        0.40 * retrieval
        + 0.20 * coverage
        + 0.15 * graph
        + 0.15 * verification
        + 0.10 * analysis_quality
    )
    score = max(0.0, min(1.0, round(score, 4)))
    label = (
        ConfidenceLabel.LOW.value
        if score < 0.45
        else ConfidenceLabel.MEDIUM.value
        if score < 0.70
        else ConfidenceLabel.HIGH.value
    )
    components = {
        "retrieval": round(retrieval, 4),
        "coverage": round(coverage, 4),
        "graph": round(graph, 4),
        "verification": round(verification, 4),
        "claim_support": round(claim_report.support, 4),
        "analysis": round(analysis_quality, 4),
    }
    return Confidence(score=score, label=label, components=components)


__all__ = ["compute_confidence"]
