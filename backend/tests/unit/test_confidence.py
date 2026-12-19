from __future__ import annotations

import uuid
from dataclasses import replace

from app.domain.models import (
    ChunkHit,
    ChunkRecord,
    Citation,
    CitationReport,
    ClaimReport,
    ContextPack,
    DocumentRecord,
    QueryAnalysis,
    RelationBrief,
)
from app.retrieval.confidence import compute_confidence


def _doc() -> DocumentRecord:
    doc_id = uuid.uuid4()
    return DocumentRecord(
        id=doc_id,
        source_id=uuid.uuid4(),
        canonical_uri=f"file:///{doc_id}.md",
        provider_file_id=None,
        rel_path="q3.md",
        title="Q3",
        mime_type="text/markdown",
        modality="text",
        size_bytes=100,
        file_mtime=None,
        content_hash="hash",
        raw_hash="raw",
        version=1,
        language="en",
        summary="Q3 report",
        topics=("pricing",),
        status="ready",
        parser_version="v2",
        embedding_model="bge",
        embedding_version=1,
        chunk_count=1,
        error=None,
        indexed_at=None,
        deleted_at=None,
        created_at=None,  # type: ignore[arg-type]
        updated_at=None,  # type: ignore[arg-type]
    )


def _hit(score: float = 4.0) -> ChunkHit:
    doc = _doc()
    chunk = ChunkRecord(
        id=uuid.uuid4(),
        doc_id=doc.id,
        chunk_index=0,
        text="Revenue grew 18% in enterprise accounts.",
        embed_text="Revenue grew 18% in enterprise accounts.",
        content_hash="c",
        token_count=8,
        char_start=0,
        char_end=40,
        page_start=None,
        page_end=None,
        section_path=(),
        metadata={},
    )
    return ChunkHit(chunk=chunk, doc=doc, fusion_score=0.8, rerank_score=score)


def _analysis(entities=("Acme",)) -> QueryAnalysis:
    return QueryAnalysis(
        intent="explain",
        entities=entities,
        keywords=("pricing",),
        modalities=(),
        source_ids=(),
        date_from=None,
        date_to=None,
        hop_budget=1,
        needs_related=True,
        parsed=True,
    )


def test_confidence_is_zero_without_evidence():
    confidence = compute_confidence(
        analysis=_analysis(),
        hits=[],
        related=[],
        citation_report=CitationReport("", frozenset(), (), (), 0.0),
        claim_report=ClaimReport(0, 0, 0.0),
        pack=ContextPack(evidence=(), related=(), query_entities=("Acme",)),
    )
    assert confidence.score < 0.25
    assert confidence.label == "low"
    assert set(confidence.components) >= {"retrieval", "coverage", "graph", "verification", "analysis"}


def test_confidence_reaches_high_with_support_and_relations():
    evidence = _hit()
    brief = RelationBrief(
        doc_id=uuid.uuid4(),
        title="pricing.md",
        file_name="pricing.md",
        summary="pricing",
        topics=("pricing",),
        kinds=("entity_overlap", "semantic"),
        strength=0.8,
        bridge="shares Acme",
        usefulness="adds detail",
    )
    pack = ContextPack(
        evidence=(),
        related=(brief,),
        query_entities=("Acme",),
        evidence_entity_names=("Acme",),
    )
    citation = Citation(
        id="S1",
        doc_id=evidence.doc.id,
        chunk_id=evidence.chunk.id,
        file_name="q3.md",
        title="Q3",
        section="",
        page=None,
        quote=evidence.chunk.text,
        char_start=0,
        char_end=40,
    )
    confidence = compute_confidence(
        analysis=_analysis(),
        hits=[evidence],
        related=[brief],
        citation_report=CitationReport("x [S1]", frozenset({1}), (), (citation,), 1.0),
        claim_report=ClaimReport(3, 3, 1.0),
        pack=pack,
    )
    assert confidence.score >= 0.7
    assert confidence.label == "high"
    assert 0.0 <= confidence.components["graph"] <= 1.0


def test_confidence_labels_are_monotonic():
    citation = CitationReport("x", frozenset({1}), (), (), 1.0)
    claim = ClaimReport(1, 1, 1.0)
    pack = ContextPack(evidence=(), related=(), query_entities=())
    low = compute_confidence(
        analysis=_analysis(), hits=[], related=[], citation_report=CitationReport("", frozenset(), (), (), 0.0),
        claim_report=ClaimReport(0, 0, 0.0), pack=pack,
    )
    high = compute_confidence(
        analysis=_analysis(), hits=[_hit(6.0)], related=[], citation_report=citation,
        claim_report=claim, pack=replace(pack, evidence_entity_names=("Acme",)),
    )
    assert high.score > low.score
