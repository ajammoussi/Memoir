"""Context packing: evidence, relation briefs, actions, token budget."""

from __future__ import annotations

import logging

from app.domain.enums import Intent
from app.domain.models import (
    ActionRecord,
    ActionView,
    ChunkHit,
    ContextPack,
    Evidence,
    QueryAnalysis,
    RelationBrief,
)
from app.retrieval.citations import term_is_present
from app.retrieval.expand import Expansion
from app.settings import Settings

log = logging.getLogger("memoir.context")

MAX_ACTION_ITEMS = 10


def _tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _evidence_from_hit(hit: ChunkHit, citation_id: str) -> Evidence:
    text = hit.chunk.text
    quote = text[:500].strip()
    return Evidence(
        citation_id=citation_id,
        chunk_id=hit.chunk.id,
        doc_id=hit.doc.id,
        doc_title=hit.doc.title,
        file_name=_file_name(hit.doc.rel_path),
        section_path=hit.chunk.section_path,
        page_start=hit.chunk.page_start,
        quote=quote,
        rerank_score=hit.score,
        char_start=0,
        char_end=min(len(quote), len(text)),
        text=text,
    )


def _file_name(path: str) -> str:
    return path.replace("\\", "/").rsplit("/", 1)[-1]


def build_pack(
    *,
    query: str,
    analysis: QueryAnalysis,
    hits: list[ChunkHit],
    expansion: Expansion,
    actions: list[ActionRecord],
    history: list[dict],
    settings: Settings,
    evidence_entities: dict[str, set[str]] | None = None,
    action_chunks: dict | None = None,
    collections: list[dict] | None = None,
) -> ContextPack:
    evidence: list[Evidence] = []
    budget = settings.max_context_tokens
    used = 0
    for hit in hits[: settings.max_evidence_chunks]:
        citation_id = f"S{len(evidence) + 1}"
        item = _evidence_from_hit(hit, citation_id)
        cost = _tokens(item.quote)
        if evidence and used + cost > budget:
            break
        evidence.append(item)
        used += cost

    related: list[RelationBrief] = []
    running = len(evidence)
    for brief in expansion.related[: settings.max_related]:
        evidence_ids: list[Evidence] = []
        for item in brief.evidence[:2]:
            citation_id = f"S{running + 1}"
            evidence_ids.append(
                Evidence(
                    citation_id=citation_id,
                    chunk_id=item.chunk_id,
                    doc_id=item.doc_id,
                    doc_title=item.doc_title,
                    file_name=item.file_name,
                    section_path=item.section_path,
                    page_start=item.page_start,
                    quote=item.quote,
                    rerank_score=item.rerank_score,
                    char_start=item.char_start,
                    char_end=item.char_end,
                    text=item.text,
                )
            )
            running += 1
        used += sum(_tokens(e.quote) for e in evidence_ids)
        related.append(
            RelationBrief(
                doc_id=brief.doc_id,
                title=brief.title,
                file_name=brief.file_name,
                summary=brief.summary,
                topics=brief.topics,
                kinds=brief.kinds,
                strength=brief.strength,
                shared_entities=brief.shared_entities,
                shared_topics=brief.shared_topics,
                bridge=brief.bridge,
                usefulness=brief.usefulness,
                evidence=tuple(evidence_ids),
            )
        )

    action_views: list[ActionView] = []
    if analysis.intent == Intent.ACTION:
        chunk_map = action_chunks or {}
        seen_chunks: dict = {
            item.chunk_id: item.citation_id
            for item in [*evidence, *(e for brief in related for e in brief.evidence)]
        }
        for action in actions[:MAX_ACTION_ITEMS]:
            citation_id: str | None = None
            chunk = chunk_map.get(action.chunk_id) if action.chunk_id else None
            if action.chunk_id and action.chunk_id in seen_chunks:
                citation_id = seen_chunks[action.chunk_id]
            elif chunk is not None:
                running += 1
                citation_id = f"S{running}"
                seen_chunks[chunk.id] = citation_id
                evidence.append(
                    Evidence(
                        citation_id=citation_id,
                        chunk_id=chunk.id,
                        doc_id=chunk.doc_id,
                        doc_title=action.file_name,
                        file_name=action.file_name,
                        section_path=chunk.section_path,
                        page_start=chunk.page_start,
                        quote=chunk.text[:500].strip(),
                        rerank_score=0.0,
                        char_start=0,
                        char_end=min(500, len(chunk.text)),
                        text=chunk.text,
                    )
                )
            action_views.append(
                ActionView(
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
                    citation_id=citation_id,
                )
            )

    entity_map = evidence_entities or {}
    all_names = [name for names in entity_map.values() for name in names]
    query_entities = tuple(analysis.entities)
    evidence_entity_names = tuple(
        entity
        for entity in query_entities
        if any(term_is_present(entity, name) for name in all_names)
    )

    return ContextPack(
        evidence=tuple(evidence),
        related=tuple(related),
        actions=tuple(action_views),
        query_entities=query_entities,
        evidence_entity_names=evidence_entity_names,
        history=tuple(history),
        expected_related_doc_ids=tuple(brief.doc_id for brief in related[:3]),
        collections=tuple(collections or ()),
        truncated=len(hits) > len(evidence) or len(expansion.related) > len(related),
    )


def collect_evidence(pack: ContextPack) -> list[Evidence]:
    evidence = list(pack.evidence)
    for brief in pack.related:
        evidence.extend(brief.evidence)
    return evidence


__all__ = ["build_pack", "collect_evidence"]
