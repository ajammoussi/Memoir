"""Closed vocabularies shared by the domain, persistence and API layers."""

from __future__ import annotations

from enum import StrEnum


class Modality(StrEnum):
    TEXT = "text"
    PDF = "pdf"
    OFFICE = "office"
    TABLE = "table"
    IMAGE = "image"
    AUDIO = "audio"
    CODE = "code"


class DocStatus(StrEnum):
    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    PARTIAL = "partial"
    FAILED = "failed"
    DELETED = "deleted"


RETRIEVABLE_STATUSES = (DocStatus.READY, DocStatus.PARTIAL)


class SourceKind(StrEnum):
    LOCAL = "local"
    GDRIVE = "gdrive"
    ONEDRIVE = "onedrive"
    UPLOAD = "upload"


class JobKind(StrEnum):
    INGEST_FILE = "ingest_file"
    DELETE_DOC = "delete_doc"
    REINDEX_DOC = "reindex_doc"
    REBUILD_EDGES = "rebuild_edges"
    REBUILD_COLLECTIONS = "rebuild_collections"
    RECONCILE_SOURCE = "reconcile_source"
    POLL_SOURCE = "poll_source"
    GC_CACHE = "gc_cache"
    RECONCILE_VECTORS = "reconcile_vectors"


class JobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class EdgeKind(StrEnum):
    SEMANTIC = "semantic"
    TOPIC_OVERLAP = "topic_overlap"
    ENTITY_OVERLAP = "entity_overlap"
    EXPLICIT_LINK = "explicit_link"
    SAME_SOURCE = "same_source"


class EntityType(StrEnum):
    PERSON = "person"
    ORGANIZATION = "organization"
    PROJECT = "project"
    PRODUCT = "product"
    TECHNOLOGY = "technology"
    CONCEPT = "concept"
    METHOD = "method"
    DATASET = "dataset"
    METRIC = "metric"
    LOCATION = "location"
    EVENT = "event"
    DOCUMENT = "document"
    POLICY = "policy"
    RISK = "risk"
    REQUIREMENT = "requirement"


ENTITY_TYPES = [t.value for t in EntityType]


class Predicate(StrEnum):
    USES = "USES"
    IMPLEMENTS = "IMPLEMENTS"
    DEPENDS_ON = "DEPENDS_ON"
    PART_OF = "PART_OF"
    AUTHORED_BY = "AUTHORED_BY"
    PUBLISHED_BY = "PUBLISHED_BY"
    LOCATED_IN = "LOCATED_IN"
    OCCURRED_ON = "OCCURRED_ON"
    CONTRASTS_WITH = "CONTRASTS_WITH"
    EXTENDS = "EXTENDS"
    EVALUATES = "EVALUATES"
    MEASURES = "MEASURES"
    CAUSES = "CAUSES"
    PRECEDES = "PRECEDES"
    RELATED_TO = "RELATED_TO"


PREDICATES = [p.value for p in Predicate]


class ActionKind(StrEnum):
    TASK = "task"
    DEADLINE = "deadline"
    DECISION = "decision"
    FOLLOW_UP = "follow_up"
    COMMITMENT = "commitment"


class ActionStatus(StrEnum):
    OPEN = "open"
    DONE = "done"
    DISMISSED = "dismissed"


class ExtractorKind(StrEnum):
    LLM = "llm"
    RULE = "rule"
    LINK = "link"
    GLINER = "gliner"
    FALLBACK = "fallback"


class Intent(StrEnum):
    LOOKUP = "lookup"
    EXPLAIN = "explain"
    COMPARE = "compare"
    SUMMARIZE = "summarize"
    RELATIONSHIP = "relationship"
    RECENT = "recent"
    LIST = "list"
    ACTION = "action"


class ConfidenceLabel(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class ChatRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"


__all__ = [
    "ENTITY_TYPES",
    "PREDICATES",
    "RETRIEVABLE_STATUSES",
    "ActionKind",
    "ActionStatus",
    "ChatRole",
    "ConfidenceLabel",
    "DocStatus",
    "EdgeKind",
    "EntityType",
    "ExtractorKind",
    "Intent",
    "JobKind",
    "JobStatus",
    "Modality",
    "Predicate",
    "SourceKind",
]
