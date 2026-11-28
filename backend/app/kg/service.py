"""Knowledge-graph enrichment entry point called after a document is indexed."""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections import Counter

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.domain.enums import DocStatus
from app.kg.actions import ActionDraft, extract_actions
from app.kg.entities import MentionDraft, extract_mentions
from app.kg.relations import RawRelation, llm_relations, relation_density, rule_relations
from app.kg.resolve import ResolvedMention, resolve_mentions
from app.llm.ollama import get_llm
from app.settings import get_settings

log = logging.getLogger("memoir.kg")

MAX_GLINER_CHUNKS = 60
MAX_RELATION_CHUNKS = 40


async def on_document_ready(doc_id: uuid.UUID) -> dict:
    settings = get_settings()
    llm = get_llm()

    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        doc = await repos.documents.get(doc_id)
        if doc is None or doc.status not in (DocStatus.READY, DocStatus.PARTIAL):
            return {"skipped": True}
        chunks = await repos.chunks.list_for_doc(doc_id)
        if not chunks:
            return {"skipped": True, "reason": "no_chunks"}

        per_chunk: dict[uuid.UUID, list[ResolvedMention]] = {}
        entity_cache: dict[tuple[str, str], object] = {}
        mention_rows: list[dict] = []
        doc_entity_counts: Counter[uuid.UUID] = Counter()

        for index, chunk in enumerate(chunks):
            use_gliner = settings.gliner_enabled and index < MAX_GLINER_CHUNKS
            drafts: list[MentionDraft] = await asyncio.to_thread(
                extract_mentions, chunk.text, use_gliner=use_gliner
            )
            resolved = await resolve_mentions(repos, drafts, existing=entity_cache)
            per_chunk[chunk.id] = resolved
            for mention in resolved:
                mention_rows.append(
                    {
                        "id": uuid.uuid4(),
                        "chunk_id": chunk.id,
                        "doc_id": doc_id,
                        "entity_id": mention.entity_id,
                        "surface": mention.surface[:200],
                        "char_start": mention.char_start,
                        "char_end": mention.char_end,
                        "confidence": mention.confidence,
                        "extractor": mention.extractor,
                    }
                )
                doc_entity_counts[mention.entity_id] += 1

        await repos.graph.insert_mentions(mention_rows)
        await repos.graph.replace_doc_entities(doc_id, dict(doc_entity_counts))

        relation_rows = await _relations_for_chunks(
            repos, doc_id, chunks, per_chunk, llm, settings
        )
        await repos.graph.insert_relations(relation_rows)
        await repos.graph.recompute_entity_counts()

        actions = await extract_actions(
            llm=llm,
            chunks=chunks,
            summary=doc.summary,
            model=settings.ollama_chat_model,
            prompt_version=settings.prompt_version,
            cache=repos.cache,
        )
        await repos.actions.replace_for_doc(
            doc_id, [_action_row(doc_id, action) for action in actions]
        )
        await session.commit()

    stats = {
        "doc_id": str(doc_id),
        "mentions": len(mention_rows),
        "entities": len(doc_entity_counts),
        "relations": len(relation_rows),
        "actions": len(actions),
    }
    log.info("kg enriched %s", stats)
    return stats


async def _relations_for_chunks(
    repos: Repos,
    doc_id: uuid.UUID,
    chunks,
    per_chunk: dict[uuid.UUID, list[ResolvedMention]],
    llm,
    settings,
) -> list[dict]:
    scored = sorted(
        chunks,
        key=lambda chunk: (
            -relation_density(len(per_chunk.get(chunk.id, [])), chunk.token_count),
            chunk.chunk_index,
        ),
    )
    selected = [chunk for chunk in scored if len(per_chunk.get(chunk.id, [])) >= 2][
        :MAX_RELATION_CHUNKS
    ]
    rows: list[dict] = []
    for position, chunk in enumerate(selected):
        mentions = per_chunk.get(chunk.id, [])
        surfaces = {m.surface.casefold(): m.entity_id for m in mentions}
        names = {m.surface for m in mentions}
        raw: list[RawRelation] = rule_relations(chunk.text, names)
        if position < MAX_RELATION_CHUNKS and chunk.token_count <= 1200:
            raw.extend(
                await llm_relations(
                    llm,
                    chunk.text,
                    names,
                    model=settings.ollama_chat_model,
                    prompt_version=settings.prompt_version,
                    cache=repos.cache,
                )
            )
        for item in raw:
            subject_id = surfaces.get(item.subject.casefold())
            object_id = surfaces.get(item.object.casefold())
            if subject_id is None or object_id is None or subject_id == object_id:
                continue
            char_start = chunk.text.find(item.subject)
            rows.append(
                {
                    "id": uuid.uuid4(),
                    "subject_id": subject_id,
                    "predicate": item.predicate,
                    "predicate_raw": item.predicate_raw[:200],
                    "object_id": object_id,
                    "doc_id": doc_id,
                    "chunk_id": chunk.id,
                    "char_start": max(0, char_start),
                    "char_end": max(0, char_start) + len(item.subject) if char_start >= 0 else None,
                    "confidence": item.confidence,
                    "extractor": item.extractor,
                }
            )
    return rows


def _action_row(doc_id: uuid.UUID, action: ActionDraft) -> dict:
    import hashlib

    return {
        "id": uuid.uuid4(),
        "chunk_id": action.chunk_id if isinstance(action.chunk_id, uuid.UUID) else None,
        "text": action.text,
        "text_hash": hashlib.sha256(action.text.casefold().strip().encode()).hexdigest(),
        "kind": action.kind,
        "due_date": action.due_date,
        "owner": action.owner,
        "confidence": action.confidence,
        "extractor": action.extractor,
        "evidence_quote": action.evidence_quote,
        "status": "open",
    }


__all__ = ["on_document_ready"]
