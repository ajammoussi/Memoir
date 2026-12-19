"""Domain -> API schema mapping. No ORM objects cross this boundary."""

from __future__ import annotations

import uuid
from datetime import date

from app.api.schemas import (
    ActionView,
    ChunkView,
    CitationView,
    CollectionView,
    ConfidenceView,
    DocumentSummary,
    GraphEdgeView,
    GraphHighlight,
    GraphNodeView,
    GraphView,
    JobView,
    RelatedDocument,
    RelatedEvidence,
    SourceRef,
    SourceView,
    WhyRelated,
)
from app.domain.models import (
    ActionRecord,
    ChunkRecord,
    Citation,
    CollectionRecord,
    Confidence,
    DocumentRecord,
    JobRecord,
    RelationBrief,
    SourceRecord,
)
from app.domain.models import (
    ActionView as ActionViewRecord,
)
from app.domain.models import (
    GraphView as GraphViewRecord,
)


def file_name_of(uri_or_path: str) -> str:
    return uri_or_path.replace("\\", "/").rsplit("/", 1)[-1]


def document_summary(
    doc: DocumentRecord,
    *,
    collection_id: uuid.UUID | None = None,
    collection_label: str | None = None,
) -> DocumentSummary:
    return DocumentSummary(
        id=doc.id,
        file_name=file_name_of(doc.rel_path or doc.canonical_uri),
        title=doc.title,
        file_path=doc.canonical_uri,
        modality=doc.modality,
        summary=doc.summary,
        topics=list(doc.topics),
        num_chunks=doc.chunk_count,
        status=doc.status,
        collection_id=collection_id,
        collection_label=collection_label,
        updated_at=doc.updated_at,
        enriching=doc.enriched_version != doc.version,
        version=doc.version,
    )


def chunk_view(chunk: ChunkRecord) -> ChunkView:
    return ChunkView(
        id=chunk.id,
        chunk_index=chunk.chunk_index,
        text=chunk.text,
        page_start=chunk.page_start,
        page_end=chunk.page_end,
        section_path=list(chunk.section_path),
        char_start=chunk.char_start,
        char_end=chunk.char_end,
    )


def citation_view(citation: Citation) -> CitationView:
    return CitationView(
        id=citation.id,
        doc_id=citation.doc_id,
        chunk_id=citation.chunk_id,
        file_name=citation.file_name,
        title=citation.title,
        section=citation.section,
        page=citation.page,
        quote=citation.quote,
        char_start=citation.char_start,
        char_end=citation.char_end,
    )


def related_document(brief: RelationBrief) -> RelatedDocument:
    return RelatedDocument(
        doc_id=brief.doc_id,
        title=brief.title,
        file_name=brief.file_name,
        summary=brief.summary,
        topics=list(brief.topics),
        why_related=WhyRelated(
            kinds=list(brief.kinds),
            strength=brief.strength,
            shared_entities=list(brief.shared_entities),
            shared_topics=list(brief.shared_topics),
            explanation=brief.bridge,
            usefulness=brief.usefulness,
        ),
        evidence=[
            RelatedEvidence(id=e.citation_id, chunk_id=e.chunk_id, quote=e.quote)
            for e in brief.evidence
        ],
    )


def confidence_view(confidence: Confidence) -> ConfidenceView:
    return ConfidenceView(
        score=confidence.score,
        label=confidence.label,  # type: ignore[arg-type]
        components=confidence.components,
    )


def source_ref(doc: DocumentRecord, *, score: float, cited: bool) -> SourceRef:
    return SourceRef(
        doc_id=doc.id,
        file_name=file_name_of(doc.rel_path),
        title=doc.title,
        modality=doc.modality,
        score=score,
        cited=cited,
    )


def graph_view(view: GraphViewRecord) -> GraphView:
    return GraphView(
        nodes=[
            GraphNodeView(
                id=n.id,
                kind=n.kind,  # type: ignore[arg-type]
                label=n.label,
                doc_id=n.doc_id,
                entity_id=n.entity_id,
                entity_type=n.entity_type,
                modality=n.modality,
                topics=list(n.topics),
                summary=n.summary,
                collection_id=n.collection_id,
                collection_label=n.collection_label,
                degree=n.degree,
                score=n.score,
            )
            for n in view.nodes
        ],
        edges=[
            GraphEdgeView(source=e.source, target=e.target, kind=e.kind, weight=e.weight, label=e.label)
            for e in view.edges
        ],
        highlight=GraphHighlight(
            doc_ids=list(view.highlight_doc_ids), entity_ids=list(view.highlight_entity_ids)
        ),
        revision=view.revision,
        truncated=view.truncated,
    )


def action_view(action: ActionRecord | ActionViewRecord) -> ActionView:
    if isinstance(action, ActionViewRecord):
        return ActionView(
            id=action.id,
            doc_id=action.doc_id,
            file_name=action.file_name,
            text=action.text,
            kind=action.kind,
            due_date=action.due_date,
            owner=action.owner,
            evidence_quote=action.evidence_quote,
            chunk_id=action.chunk_id,
            status=action.status,
            citation_id=action.citation_id,
        )
    return ActionView(
        id=action.id,
        doc_id=action.doc_id,
        file_name=action.file_name or file_name_of(action.text),
        text=action.text,
        kind=action.kind,
        due_date=action.due_date,
        owner=action.owner,
        evidence_quote=action.evidence_quote,
        chunk_id=action.chunk_id,
        status=action.status,
    )


def collection_view(
    record: CollectionRecord,
    *,
    top_topics: list[str] | None = None,
    top_entities: list[dict] | None = None,
) -> CollectionView:
    return CollectionView(
        id=record.id,
        label=record.label,
        summary=record.summary,
        doc_count=record.doc_count,
        top_topics=top_topics or list(record.top_topics),
        top_entities=top_entities or list(record.top_entities),
    )


def job_view(job: JobRecord) -> JobView:
    return JobView(
        id=job.id,
        kind=job.kind,
        status=job.status,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        payload=job.payload,
        last_error=job.last_error,
        run_after=job.run_after,
        created_at=job.created_at,
        updated_at=job.updated_at,
    )


def source_view(source: SourceRecord) -> SourceView:
    return SourceView(
        id=source.id,
        kind=source.kind,
        uri=source.uri,
        display_name=source.display_name,
        recursive=source.recursive,
        include_globs=list(source.include_globs),
        exclude_globs=list(source.exclude_globs),
        enabled=source.enabled,
        last_scan_at=source.last_scan_at,
        last_error=source.last_error,
    )


def iso(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, date):
        return value.isoformat()
    return value.isoformat() if value is not None else ""


__all__ = [
    "action_view",
    "chunk_view",
    "citation_view",
    "collection_view",
    "confidence_view",
    "document_summary",
    "file_name_of",
    "graph_view",
    "iso",
    "job_view",
    "related_document",
    "source_ref",
    "source_view",
]
