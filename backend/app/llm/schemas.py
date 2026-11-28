"""Pydantic schemas passed to Ollama structured output."""

from __future__ import annotations

from pydantic import BaseModel, Field

from app.domain.enums import Intent


class QueryAnalysisSchema(BaseModel):
    intent: Intent
    entities: list[str] = Field(default_factory=list)
    keywords: list[str] = Field(default_factory=list)
    hop_budget: int = Field(default=1, ge=0, le=2)
    needs_related: bool = True
    modalities: list[str] = Field(default_factory=list)


class RelatedNoteSchema(BaseModel):
    doc_id: str
    note: str
    citations: list[str] = Field(default_factory=list)


class AnswerDraftSchema(BaseModel):
    answer: str
    related_notes: list[RelatedNoteSchema] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)


class RelationItemSchema(BaseModel):
    subject: str
    predicate: str
    object: str
    confidence: float = Field(ge=0, le=1)
    evidence: str = ""


class RelationsSchema(BaseModel):
    relations: list[RelationItemSchema] = Field(default_factory=list)


class ActionItemSchema(BaseModel):
    text: str
    kind: str
    due_date: str | None = None
    owner: str | None = None
    evidence_quote: str
    confidence: float = Field(default=0.7, ge=0, le=1)


class ActionsSchema(BaseModel):
    actions: list[ActionItemSchema] = Field(default_factory=list)


class SummarySchema(BaseModel):
    summary: str


class CollectionLabelSchema(BaseModel):
    label: str
    summary: str = ""


class SupportSchema(BaseModel):
    supported: bool
    reason: str = ""


__all__ = [
    "ActionItemSchema",
    "ActionsSchema",
    "AnswerDraftSchema",
    "CollectionLabelSchema",
    "QueryAnalysisSchema",
    "RelatedNoteSchema",
    "RelationsSchema",
    "SummarySchema",
    "SupportSchema",
]
