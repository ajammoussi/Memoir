"""Immutable domain records exchanged between repositories, services and the API."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any


@dataclass(frozen=True)
class SourceRecord:
    id: uuid.UUID
    kind: str
    uri: str
    display_name: str
    recursive: bool
    include_globs: tuple[str, ...]
    exclude_globs: tuple[str, ...]
    enabled: bool
    cursor: dict
    last_scan_at: datetime | None
    last_error: str | None

    @classmethod
    def from_row(cls, row: Any) -> SourceRecord:
        return cls(
            id=row.id,
            kind=row.kind,
            uri=row.uri,
            display_name=row.display_name,
            recursive=row.recursive,
            include_globs=tuple(row.include_globs or ()),
            exclude_globs=tuple(row.exclude_globs or ()),
            enabled=row.enabled,
            cursor=dict(row.cursor or {}),
            last_scan_at=row.last_scan_at,
            last_error=row.last_error,
        )


@dataclass(frozen=True)
class DocumentRecord:
    id: uuid.UUID
    source_id: uuid.UUID
    canonical_uri: str
    provider_file_id: str | None
    rel_path: str
    title: str
    mime_type: str
    modality: str
    size_bytes: int | None
    file_mtime: datetime | None
    content_hash: str
    raw_hash: str | None
    version: int
    language: str | None
    summary: str
    topics: tuple[str, ...]
    status: str
    parser_version: str
    embedding_model: str
    embedding_version: int
    chunk_count: int
    error: str | None
    indexed_at: datetime | None
    deleted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    enriched_version: int | None = None

    @classmethod
    def from_row(cls, row: Any) -> DocumentRecord:
        return cls(
            id=row.id,
            source_id=row.source_id,
            canonical_uri=row.canonical_uri,
            provider_file_id=row.provider_file_id,
            rel_path=row.rel_path,
            title=row.title,
            mime_type=row.mime_type,
            modality=row.modality,
            size_bytes=row.size_bytes,
            file_mtime=row.file_mtime,
            content_hash=row.content_hash,
            raw_hash=row.raw_hash,
            version=row.version,
            language=row.language,
            summary=row.summary or "",
            topics=tuple(row.topics or ()),
            status=row.status,
            parser_version=row.parser_version,
            embedding_model=row.embedding_model,
            embedding_version=row.embedding_version,
            chunk_count=row.chunk_count,
            error=row.error,
            indexed_at=row.indexed_at,
            deleted_at=row.deleted_at,
            created_at=row.created_at,
            updated_at=row.updated_at,
            enriched_version=row.enriched_version,
        )


@dataclass(frozen=True)
class ChunkRecord:
    id: uuid.UUID
    doc_id: uuid.UUID
    chunk_index: int
    text: str
    embed_text: str
    content_hash: str
    token_count: int
    char_start: int
    char_end: int
    page_start: int | None
    page_end: int | None
    section_path: tuple[str, ...]
    metadata: dict

    @classmethod
    def from_row(cls, row: Any) -> ChunkRecord:
        return cls(
            id=row.id,
            doc_id=row.doc_id,
            chunk_index=row.chunk_index,
            text=row.text,
            embed_text=row.embed_text,
            content_hash=row.content_hash,
            token_count=row.token_count,
            char_start=row.char_start,
            char_end=row.char_end,
            page_start=row.page_start,
            page_end=row.page_end,
            section_path=tuple(row.section_path or ()),
            metadata=dict(row.chunk_metadata or {}),
        )


@dataclass(frozen=True)
class JobRecord:
    id: uuid.UUID
    kind: str
    payload: dict
    dedupe_key: str | None
    status: str
    priority: int
    attempts: int
    max_attempts: int
    run_after: datetime
    lease_until: datetime | None
    last_error: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_row(cls, row: Any) -> JobRecord:
        return cls(
            id=row.id,
            kind=row.kind,
            payload=dict(row.payload or {}),
            dedupe_key=row.dedupe_key,
            status=row.status,
            priority=row.priority,
            attempts=row.attempts,
            max_attempts=row.max_attempts,
            run_after=row.run_after,
            lease_until=row.lease_until,
            last_error=row.last_error,
            created_at=row.created_at,
            updated_at=row.updated_at,
        )


@dataclass(frozen=True)
class ChatMessageRecord:
    id: uuid.UUID
    session_id: uuid.UUID
    role: str
    content: str
    citations: list[dict]
    related: list[dict]
    graph: dict
    confidence: dict
    warnings: tuple[str, ...]
    created_at: datetime

    @classmethod
    def from_row(cls, row: Any) -> ChatMessageRecord:
        return cls(
            id=row.id,
            session_id=row.session_id,
            role=row.role,
            content=row.content,
            citations=list(row.citations or []),
            related=list(row.related or []),
            graph=dict(row.graph or {}),
            confidence=dict(row.confidence or {}),
            warnings=tuple(row.warnings or ()),
            created_at=row.created_at,
        )


@dataclass(frozen=True)
class EntityRecord:
    id: uuid.UUID
    type: str
    canonical_name: str
    description: str
    mention_count: int
    doc_count: int

    @classmethod
    def from_row(cls, row: Any) -> EntityRecord:
        return cls(
            id=row.id,
            type=row.type,
            canonical_name=row.canonical_name,
            description=row.description or "",
            mention_count=row.mention_count,
            doc_count=row.doc_count,
        )


@dataclass(frozen=True)
class EdgeRecord:
    src_doc_id: uuid.UUID
    dst_doc_id: uuid.UUID
    kind: str
    score: float
    evidence: dict
    algorithm: str

    @classmethod
    def from_row(cls, row: Any) -> EdgeRecord:
        return cls(
            src_doc_id=row.src_doc_id,
            dst_doc_id=row.dst_doc_id,
            kind=row.kind,
            score=float(row.score),
            evidence=dict(row.evidence or {}),
            algorithm=row.algorithm,
        )

    def other(self, doc_id: uuid.UUID) -> uuid.UUID:
        return self.dst_doc_id if self.src_doc_id == doc_id else self.src_doc_id


@dataclass(frozen=True)
class CollectionRecord:
    id: uuid.UUID
    label: str
    summary: str
    algorithm: str
    doc_count: int = 0
    top_topics: tuple[str, ...] = ()
    top_entities: tuple[dict, ...] = ()

    @classmethod
    def from_row(cls, row: Any) -> CollectionRecord:
        return cls(
            id=row.id,
            label=row.label,
            summary=row.summary or "",
            algorithm=row.algorithm,
            doc_count=getattr(row, "doc_count", 0) or 0,
        )


@dataclass(frozen=True)
class ActionRecord:
    id: uuid.UUID
    doc_id: uuid.UUID
    chunk_id: uuid.UUID | None
    text: str
    text_hash: str
    kind: str
    due_date: date | None
    owner: str | None
    confidence: float
    extractor: str
    evidence_quote: str
    status: str
    file_name: str = ""

    @classmethod
    def from_row(cls, row: Any) -> ActionRecord:
        return cls(
            id=row.id,
            doc_id=row.doc_id,
            chunk_id=row.chunk_id,
            text=row.text,
            text_hash=row.text_hash,
            kind=row.kind,
            due_date=row.due_date,
            owner=row.owner,
            confidence=float(row.confidence),
            extractor=row.extractor,
            evidence_quote=row.evidence_quote,
            status=row.status,
            file_name=getattr(row, "file_name", "") or "",
        )


@dataclass(frozen=True)
class ChunkHit:
    """A hybrid-retrieval hit hydrated from Postgres."""

    chunk: ChunkRecord
    doc: DocumentRecord
    fusion_score: float
    dense_score: float = 0.0
    sparse_score: float = 0.0
    rerank_score: float | None = None

    @property
    def score(self) -> float:
        return self.rerank_score if self.rerank_score is not None else self.fusion_score

    def with_rerank(self, score: float) -> ChunkHit:
        return ChunkHit(
            chunk=self.chunk,
            doc=self.doc,
            fusion_score=self.fusion_score,
            dense_score=self.dense_score,
            sparse_score=self.sparse_score,
            rerank_score=score,
        )


@dataclass(frozen=True)
class DocHit:
    doc: DocumentRecord
    score: float
    chunks: tuple[ChunkRecord, ...] = ()


@dataclass(frozen=True)
class Evidence:
    citation_id: str
    chunk_id: uuid.UUID
    doc_id: uuid.UUID
    doc_title: str
    file_name: str
    section_path: tuple[str, ...]
    page_start: int | None
    quote: str
    rerank_score: float
    char_start: int = 0
    char_end: int = 0
    text: str = ""

    @property
    def section(self) -> str:
        return " > ".join(self.section_path)


@dataclass(frozen=True)
class RelationBrief:
    doc_id: uuid.UUID
    title: str
    file_name: str
    summary: str
    topics: tuple[str, ...]
    kinds: tuple[str, ...]
    strength: float
    shared_entities: tuple[dict, ...] = ()
    shared_topics: tuple[str, ...] = ()
    bridge: str = ""
    usefulness: str = ""
    evidence: tuple[Evidence, ...] = ()


@dataclass(frozen=True)
class Citation:
    id: str
    doc_id: uuid.UUID
    chunk_id: uuid.UUID
    file_name: str
    title: str
    section: str
    page: int | None
    quote: str
    char_start: int
    char_end: int


@dataclass(frozen=True)
class Confidence:
    score: float
    label: str
    components: dict[str, float]


@dataclass(frozen=True)
class ActionView:
    id: uuid.UUID
    doc_id: uuid.UUID
    file_name: str
    text: str
    kind: str
    due_date: date | None
    owner: str | None
    evidence_quote: str
    chunk_id: uuid.UUID | None
    status: str
    citation_id: str | None = None


@dataclass(frozen=True)
class ContextPack:
    evidence: tuple[Evidence, ...]
    related: tuple[RelationBrief, ...]
    actions: tuple[ActionView, ...] = ()
    query_entities: tuple[str, ...] = ()
    evidence_entity_names: tuple[str, ...] = ()
    history: tuple[dict, ...] = ()
    expected_related_doc_ids: tuple[uuid.UUID, ...] = ()
    collections: tuple[dict, ...] = ()
    truncated: bool = False


@dataclass(frozen=True)
class QueryAnalysis:
    intent: str
    entities: tuple[str, ...]
    keywords: tuple[str, ...]
    modalities: tuple[str, ...]
    source_ids: tuple[uuid.UUID, ...]
    date_from: date | None
    date_to: date | None
    hop_budget: int
    needs_related: bool
    parsed: bool = False

    def as_dict(self) -> dict:
        return {
            "intent": self.intent,
            "entities": list(self.entities),
            "keywords": list(self.keywords),
            "modalities": list(self.modalities),
            "source_ids": [str(s) for s in self.source_ids],
            "hop_budget": self.hop_budget,
            "needs_related": self.needs_related,
        }


@dataclass(frozen=True)
class SearchHit:
    doc: DocumentRecord
    chunk: ChunkRecord
    score: float
    rerank_score: float | None
    chunk_text: str


@dataclass(frozen=True)
class AnswerDraft:
    answer: str = ""
    related_notes: tuple[dict, ...] = ()
    uncertainties: tuple[str, ...] = ()


@dataclass(frozen=True)
class CitationReport:
    cleaned: str
    used: frozenset[int]
    unknown: tuple[int, ...]
    citations: tuple[Citation, ...]
    coverage: float


@dataclass(frozen=True)
class ClaimReport:
    supported: int
    total: int
    support: float
    uncited: int = 0
    weak_sentences: tuple[str, ...] = ()


@dataclass(frozen=True)
class GraphNode:
    id: str
    kind: str
    label: str
    doc_id: uuid.UUID | None = None
    entity_id: uuid.UUID | None = None
    entity_type: str | None = None
    modality: str | None = None
    topics: tuple[str, ...] = ()
    summary: str = ""
    collection_id: uuid.UUID | None = None
    collection_label: str | None = None
    degree: int = 0
    score: float = 0.0


@dataclass(frozen=True)
class GraphEdge:
    source: str
    target: str
    kind: str
    weight: float
    label: str


@dataclass(frozen=True)
class GraphView:
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    revision: str = ""
    truncated: bool = False
    highlight_doc_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)
    highlight_entity_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)


__all__ = [
    "ActionRecord",
    "ActionView",
    "AnswerDraft",
    "ChatMessageRecord",
    "ChunkHit",
    "ChunkRecord",
    "Citation",
    "CitationReport",
    "ClaimReport",
    "CollectionRecord",
    "Confidence",
    "ContextPack",
    "DocHit",
    "DocumentRecord",
    "EdgeRecord",
    "EntityRecord",
    "Evidence",
    "GraphEdge",
    "GraphNode",
    "GraphView",
    "JobRecord",
    "QueryAnalysis",
    "RelationBrief",
    "SearchHit",
    "SourceRecord",
]
