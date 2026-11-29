"""Pydantic request/response contracts for the public API."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    postgres: bool
    qdrant: bool
    ollama: bool
    worker_last_seen: str | None = None
    chat_model: str | None = None
    version: str = "2.0.0"


class JobCounts(BaseModel):
    queued: int = 0
    running: int = 0
    failed: int = 0
    succeeded: int = 0


class WorkspaceStatus(BaseModel):
    revision: str
    documents: int
    chunks: int
    jobs: JobCounts
    last_indexed_at: str | None = None


class DocumentSummary(BaseModel):
    id: uuid.UUID
    file_name: str
    title: str
    file_path: str
    modality: str
    summary: str = ""
    topics: list[str] = Field(default_factory=list)
    num_chunks: int = 0
    status: str
    collection_id: uuid.UUID | None = None
    collection_label: str | None = None
    updated_at: datetime
    enriching: bool = False
    version: int = 0


class ChunkView(BaseModel):
    id: uuid.UUID
    chunk_index: int
    text: str
    page_start: int | None = None
    page_end: int | None = None
    section_path: list[str] = Field(default_factory=list)
    char_start: int
    char_end: int


class WhyRelated(BaseModel):
    kinds: list[str] = Field(default_factory=list)
    strength: float = 0.0
    shared_entities: list[dict] = Field(default_factory=list)
    shared_topics: list[str] = Field(default_factory=list)
    explanation: str = ""
    usefulness: str = ""


class RelatedEvidence(BaseModel):
    id: str
    chunk_id: uuid.UUID
    quote: str


class RelatedDocument(BaseModel):
    doc_id: uuid.UUID
    title: str
    file_name: str = ""
    summary: str = ""
    topics: list[str] = Field(default_factory=list)
    why_related: WhyRelated
    evidence: list[RelatedEvidence] = Field(default_factory=list)


class CitationView(BaseModel):
    id: str
    doc_id: uuid.UUID
    chunk_id: uuid.UUID
    file_name: str
    title: str
    section: str = ""
    page: int | None = None
    quote: str
    char_start: int
    char_end: int


class SourceRef(BaseModel):
    doc_id: uuid.UUID
    file_name: str
    title: str
    modality: str
    score: float
    cited: bool = False


class ConfidenceView(BaseModel):
    score: float
    label: Literal["low", "medium", "high"]
    components: dict[str, float] = Field(default_factory=dict)


class GraphNodeView(BaseModel):
    id: str
    kind: Literal["document", "entity"]
    label: str
    doc_id: uuid.UUID | None = None
    entity_id: uuid.UUID | None = None
    entity_type: str | None = None
    modality: str | None = None
    topics: list[str] = Field(default_factory=list)
    summary: str = ""
    collection_id: uuid.UUID | None = None
    collection_label: str | None = None
    degree: int = 0
    score: float = 0.0


class GraphEdgeView(BaseModel):
    source: str
    target: str
    kind: str
    weight: float
    label: str = ""


class GraphHighlight(BaseModel):
    doc_ids: list[uuid.UUID] = Field(default_factory=list)
    entity_ids: list[uuid.UUID] = Field(default_factory=list)


class GraphView(BaseModel):
    nodes: list[GraphNodeView] = Field(default_factory=list)
    edges: list[GraphEdgeView] = Field(default_factory=list)
    highlight: GraphHighlight = Field(default_factory=GraphHighlight)
    revision: str = ""
    truncated: bool = False


class SearchHitView(BaseModel):
    doc_id: uuid.UUID
    chunk_id: uuid.UUID
    file_name: str
    title: str
    modality: str
    section: str = ""
    page: int | None = None
    chunk_text: str
    score: float
    dense_score: float = 0.0
    sparse_score: float = 0.0
    rerank_score: float | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=10, ge=1, le=50)


class SearchResponse(BaseModel):
    query: str
    results: list[SearchHitView] = Field(default_factory=list)
    related_documents: list[RelatedDocument] = Field(default_factory=list)
    graph: GraphView = Field(default_factory=GraphView)


class ChatRequest(BaseModel):
    query: str = Field(min_length=1, max_length=4000)
    session_id: str = Field(default="default", max_length=128)
    top_k: int = Field(default=10, ge=1, le=20)


class ChatResponse(BaseModel):
    message_id: uuid.UUID
    session_id: str
    answer: str
    citations: list[CitationView] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)
    related_documents: list[RelatedDocument] = Field(default_factory=list)
    graph: GraphView = Field(default_factory=GraphView)
    confidence: ConfidenceView
    warnings: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)


class MessageView(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    citations: list[dict] = Field(default_factory=list)
    related: list[dict] = Field(default_factory=list)
    graph: dict = Field(default_factory=dict)
    confidence: dict = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    created_at: datetime


class ChatHistory(BaseModel):
    session_id: str
    messages: list[MessageView] = Field(default_factory=list)


class ActionView(BaseModel):
    id: uuid.UUID
    doc_id: uuid.UUID
    file_name: str
    text: str
    kind: str
    due_date: date | None = None
    owner: str | None = None
    evidence_quote: str
    chunk_id: uuid.UUID | None = None
    status: str
    citation_id: str | None = None


class CollectionView(BaseModel):
    id: uuid.UUID
    label: str
    summary: str = ""
    doc_count: int = 0
    top_topics: list[str] = Field(default_factory=list)
    top_entities: list[dict] = Field(default_factory=list)


class DocumentDetail(BaseModel):
    document: DocumentSummary
    topics: list[str] = Field(default_factory=list)
    entities: list[dict] = Field(default_factory=list)
    related: list[RelatedDocument] = Field(default_factory=list)
    action_items: list[ActionView] = Field(default_factory=list)
    chunks: list[ChunkView] = Field(default_factory=list)
    enriching: bool = False


class EntityNode(BaseModel):
    id: uuid.UUID
    label: str
    entity_type: str
    doc_count: int = 0


class EntityEdge(BaseModel):
    source: uuid.UUID
    target: uuid.UUID
    predicate: str
    doc_id: uuid.UUID
    confidence: float


class EntityGraph(BaseModel):
    nodes: list[EntityNode] = Field(default_factory=list)
    edges: list[EntityEdge] = Field(default_factory=list)


class SourceCreate(BaseModel):
    kind: Literal["local", "gdrive", "onedrive", "upload"]
    uri: str = Field(min_length=1, max_length=4000)
    display_name: str | None = None
    recursive: bool = True
    include_globs: list[str] = Field(default_factory=list)
    exclude_globs: list[str] = Field(default_factory=list)


class SourceView(BaseModel):
    id: uuid.UUID
    kind: str
    uri: str
    display_name: str
    recursive: bool
    include_globs: list[str]
    exclude_globs: list[str]
    enabled: bool
    last_scan_at: datetime | None = None
    last_error: str | None = None


class SourcePatch(BaseModel):
    enabled: bool | None = None
    recursive: bool | None = None


class SourceCreated(BaseModel):
    source: SourceView
    job_id: uuid.UUID | None = None


class IngestRequest(BaseModel):
    path: str = Field(min_length=1, max_length=4000)
    recursive: bool = True


class IngestResponse(BaseModel):
    job_id: uuid.UUID
    source_id: uuid.UUID


class JobView(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    attempts: int
    max_attempts: int
    payload: dict = Field(default_factory=dict)
    last_error: str | None = None
    run_after: datetime
    created_at: datetime
    updated_at: datetime


class PipelineEvent(BaseModel):
    id: int
    ts: str
    level: str
    event: str
    doc_id: str | None = None
    job_id: str | None = None
    data: dict = Field(default_factory=dict)


class ReindexRequest(BaseModel):
    doc_ids: list[uuid.UUID] = Field(default_factory=list)


class RebuildEdgesRequest(BaseModel):
    doc_ids: list[uuid.UUID] = Field(default_factory=list)


class JobIdsResponse(BaseModel):
    job_ids: list[uuid.UUID] = Field(default_factory=list)


class JobIdResponse(BaseModel):
    job_id: uuid.UUID


__all__ = [
    "ActionView",
    "ChatHistory",
    "ChatRequest",
    "ChatResponse",
    "ChunkView",
    "CitationView",
    "CollectionView",
    "ConfidenceView",
    "DocumentDetail",
    "DocumentSummary",
    "EntityEdge",
    "EntityGraph",
    "EntityNode",
    "GraphEdgeView",
    "GraphHighlight",
    "GraphNodeView",
    "GraphView",
    "HealthResponse",
    "IngestRequest",
    "IngestResponse",
    "JobIdResponse",
    "JobIdsResponse",
    "JobView",
    "MessageView",
    "PipelineEvent",
    "RebuildEdgesRequest",
    "ReindexRequest",
    "RelatedDocument",
    "RelatedEvidence",
    "SearchHitView",
    "SearchRequest",
    "SearchResponse",
    "SourceCreate",
    "SourceCreated",
    "SourcePatch",
    "SourceRef",
    "SourceView",
    "WhyRelated",
    "WorkspaceStatus",
]
