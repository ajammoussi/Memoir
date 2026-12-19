"""Answer orchestration: history, query workflow, persistence, graph view."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass, field, replace
from datetime import date, datetime

from app.db.repositories import Repos
from app.domain.enums import ChatRole, ConfidenceLabel
from app.domain.models import (
    ChatMessageRecord,
    ChunkHit,
    Citation,
    Confidence,
    ContextPack,
    DocumentRecord,
    GraphView,
    RelationBrief,
)
from app.ingestion.embeddings import ModelRuntime
from app.ingestion.indexer import ChunkIndex
from app.llm.ollama import OllamaClient
from app.retrieval import context as context_mod
from app.retrieval.citations import build_citations, validate_citations
from app.retrieval.graph_view import build_graph_view
from app.retrieval.hybrid import group_by_doc, retrieve
from app.retrieval.query_graph import analyze_query, run_query
from app.retrieval.rerank import rerank
from app.retrieval.streaming import StreamHooks
from app.settings import Settings

log = logging.getLogger("memoir.answer")


@dataclass
class AnswerResult:
    answer: str
    message_id: uuid.UUID
    session_id: str
    citations: list[Citation]
    related: list[RelationBrief]
    graph: GraphView
    confidence: Confidence
    warnings: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    hits: list[ChunkHit] = field(default_factory=list)
    pack: ContextPack | None = None

    def sources(self) -> list[tuple[DocumentRecord, float, bool]]:
        cited_ids = {citation.doc_id for citation in self.citations}
        best: dict[uuid.UUID, tuple[DocumentRecord, float, bool]] = {}
        for hit in self.hits:
            doc_id = hit.doc.id
            score = hit.score
            current = best.get(doc_id)
            if current is None or score > current[1]:
                best[doc_id] = (hit.doc, score, doc_id in cited_ids)
        return sorted(best.values(), key=lambda item: -item[1])


def trim_history(messages: list[ChatMessageRecord], *, limit: int = 6) -> list[dict]:
    recent = messages[-limit:] if limit else []
    while recent and recent[0].role != ChatRole.USER:
        recent = recent[1:]
    return [{"role": message.role, "content": message.content} for message in recent]


def _jsonable(value):
    if isinstance(value, dict):
        return {key: _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    return value


def _empty_confidence() -> Confidence:
    return Confidence(
        score=0.0,
        label=ConfidenceLabel.LOW.value,
        components={
            "retrieval": 0.0,
            "coverage": 0.0,
            "graph": 0.0,
            "verification": 0.0,
            "claim_support": 0.0,
            "analysis": 0.0,
        },
    )


async def _history(repos: Repos, session_id: str, settings: Settings) -> list[dict]:
    messages = await repos.chat.history(session_id, last_n=settings.max_history_messages + 2)
    return trim_history(messages, limit=settings.max_history_messages)


async def answer_question(
    query: str,
    *,
    repos: Repos,
    index: ChunkIndex,
    runtime: ModelRuntime,
    llm: OllamaClient,
    settings: Settings,
    session_id: str = "default",
    top_k: int = 10,
    stream: StreamHooks | None = None,
) -> AnswerResult:
    document_count = await repos.documents.count()
    history = await _history(repos, session_id, settings)

    if document_count == 0:
        await repos.chat.add_message(
            session_key=session_id, role=ChatRole.USER, content=query
        )
        assistant = await repos.chat.add_message(
            session_key=session_id,
            role=ChatRole.ASSISTANT,
            content=(
                "No documents are indexed yet. Add a folder or cloud link as a source, wait for the "
                "worker to finish ingesting, then ask again."
            ),
            confidence=_empty_confidence().__dict__,
            warnings=["empty_workspace"],
        )
        return AnswerResult(
            answer=assistant.content,
            message_id=assistant.id,
            session_id=session_id,
            citations=[],
            related=[],
            graph=GraphView(nodes=(), edges=()),
            confidence=_empty_confidence(),
            warnings=["empty_workspace"],
            missing=[],
        )

    if stream is not None and stream.on_stage is not None:
        await stream.on_stage("searching")

    state = await run_query(
        query,
        session_id=session_id,
        history=history,
        repos=repos,
        index=index,
        runtime=runtime,
        llm=llm,
        settings=settings,
        top_k=top_k,
        stream=stream,
    )
    pack: ContextPack | None = state.get("pack")
    hits: list[ChunkHit] = state.get("hits", [])
    answer = state.get("answer", "").strip()
    warnings = list(state.get("warnings", []))
    missing = list(state.get("missing", []))

    if not hits and not (pack and pack.related):
        answer = (
            "I couldn't find evidence for that in this workspace. "
            + (f"Missing: {', '.join(missing)}." if missing else "")
        ).strip()
        if "no_evidence" not in warnings:
            warnings.append("no_evidence")

    confidence = state.get("confidence") or _empty_confidence()
    citations = list(build_citations(pack)) if pack else []
    if pack is not None:
        final_report = validate_citations(answer, context_mod.collect_evidence(pack))
        used_ids = final_report.used
        citations = [citation for citation in citations if int(citation.id[1:]) in used_ids]
    related = list(pack.related) if pack else []

    highlight_docs: list[uuid.UUID] = []
    for hit in hits[: settings.max_evidence_chunks]:
        if hit.doc.id not in highlight_docs:
            highlight_docs.append(hit.doc.id)
    for brief in related:
        if brief.doc_id not in highlight_docs:
            highlight_docs.append(brief.doc_id)
    graph = await build_graph_view(
        repos,
        limit=300,
        highlight_doc_ids=tuple(highlight_docs),
        include_entities=True,
        related=tuple(related),
    )

    user_message = await repos.chat.add_message(
        session_key=session_id, role=ChatRole.USER, content=query
    )
    assistant = await repos.chat.add_message(
        session_key=session_id,
        role=ChatRole.ASSISTANT,
        content=answer,
        citations=_jsonable([citation.__dict__ for citation in citations]),
        related=_jsonable(
            [
                {
                    "doc_id": brief.doc_id,
                    "title": brief.title,
                    "file_name": brief.file_name,
                    "bridge": brief.bridge,
                    "usefulness": brief.usefulness,
                    "kinds": list(brief.kinds),
                    "strength": brief.strength,
                }
                for brief in related
            ]
        ),
        graph=_jsonable(
            {
                "nodes": [node.__dict__ for node in graph.nodes],
                "edges": [edge.__dict__ for edge in graph.edges],
                "highlight": {"doc_ids": highlight_docs},
            }
        ),
        confidence=_jsonable(
            {
                "score": confidence.score,
                "label": confidence.label,
                "components": confidence.components,
            }
        ),
        warnings=warnings,
    )
    del user_message
    return AnswerResult(
        answer=answer,
        message_id=assistant.id,
        session_id=session_id,
        citations=citations,
        related=related,
        graph=graph,
        confidence=confidence,
        warnings=warnings,
        missing=missing,
        hits=hits,
        pack=pack,
    )


@dataclass
class SearchResult:
    query: str
    hits: list[ChunkHit]
    related: list[RelationBrief]
    graph: GraphView


async def search_documents(
    query: str,
    *,
    repos: Repos,
    index: ChunkIndex,
    runtime: ModelRuntime,
    llm: OllamaClient,
    settings: Settings,
    top_k: int = 10,
) -> SearchResult:
    from app.retrieval.expand import expand
    from app.retrieval.query_graph import QueryContext

    ctx = QueryContext(repos=repos, index=index, runtime=runtime, llm=llm, settings=settings)
    analysis = await analyze_query(query, ctx)
    analysis = replace(analysis, needs_related=True, hop_budget=max(analysis.hop_budget, 1))
    hits = await retrieve(
        query,
        analysis,
        repos=repos,
        index=index,
        runtime=runtime,
        settings=settings,
        top_k=top_k,
    )
    hits = await rerank(query, hits, runtime=runtime, top_n=max(top_k, 20))
    doc_hits = group_by_doc(hits)
    expansion = await expand(
        query,
        analysis,
        doc_hits,
        repos=repos,
        index=index,
        runtime=runtime,
        settings=settings,
    )
    highlight = tuple(dict.fromkeys([hit.doc.id for hit in hits] + [b.doc_id for b in expansion.related]))
    graph = await build_graph_view(
        repos,
        limit=300,
        highlight_doc_ids=highlight,
        include_entities=False,
    )
    return SearchResult(query=query, hits=hits[:top_k], related=expansion.related, graph=graph)


__all__ = ["AnswerResult", "SearchResult", "answer_question", "search_documents", "trim_history"]
