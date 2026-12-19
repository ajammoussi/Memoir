"""Deterministic entity resolution: exact alias -> exact name -> type-constrained fuzzy."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

from rapidfuzz import fuzz

from app.db.repositories import Repos
from app.kg.entities import MentionDraft

FUZZY_MERGE = 88.0
FUZZY_ALIAS = 72.0

_WHITESPACE_RE = re.compile(r"\s+")
_EDGE_PUNCT = " \t\r\n.,;:!?\"'()[]{}<>"


@dataclass(frozen=True)
class ResolvedMention:
    entity_id: uuid.UUID
    entity_type: str
    canonical_name: str
    surface: str
    char_start: int
    char_end: int
    confidence: float
    extractor: str


def normalize_surface(surface: str) -> str:
    return _WHITESPACE_RE.sub(" ", surface).strip(_EDGE_PUNCT)


async def resolve_mentions(
    repos: Repos, mentions: list[MentionDraft], *, existing: dict[tuple[str, str], Any] | None = None
) -> list[ResolvedMention]:
    """Resolve mention surfaces to entity ids, creating entities when needed.

    Fuzzy matches (72-88) create a new entity plus a `candidate` alias; only exact
    or high-confidence matches (>=88, same type) reuse an entity.
    """
    cache: dict[tuple[str, str], Any] = existing if existing is not None else {}
    resolved: list[ResolvedMention] = []
    for mention in mentions:
        surface = normalize_surface(mention.surface)
        if len(surface) < 2:
            continue
        key = (mention.type, surface.casefold())
        entity = cache.get(key)

        if entity is None:
            alias_hit = await repos.graph.alias_entity(surface)
            if alias_hit is not None and alias_hit.type == mention.type:
                entity = alias_hit
            elif alias_hit is not None:
                entity = None
        if entity is None:
            entity = await repos.graph.exact_entity(mention.type, surface)
        if entity is None:
            best = None
            best_score = 0.0
            for candidate in await repos.graph.trigram_candidates(mention.type, surface):
                score = fuzz.token_set_ratio(candidate.canonical_name.casefold(), surface.casefold())
                if score > best_score:
                    best, best_score = candidate, score
            if best is not None and best_score >= FUZZY_MERGE:
                entity = best
            else:
                entity = await repos.graph.create_entity(
                    mention.type, surface, source="rule" if mention.extractor == "rule" else mention.extractor
                )
                if best is not None and best_score >= FUZZY_ALIAS:
                    await repos.graph.add_alias(
                        entity.id, surface, source="candidate", confidence=best_score / 100.0
                    )
        if entity is None:
            continue
        cache[key] = entity
        if entity.canonical_name.casefold() != surface.casefold():
            await repos.graph.add_alias(
                entity.id,
                surface,
                source="gliner" if mention.extractor == "gliner" else "rule",
                confidence=mention.confidence,
            )
        resolved.append(
            ResolvedMention(
                entity_id=entity.id,
                entity_type=entity.type,
                canonical_name=entity.canonical_name,
                surface=surface,
                char_start=mention.char_start,
                char_end=mention.char_end,
                confidence=mention.confidence,
                extractor=mention.extractor,
            )
        )
    return resolved


__all__ = ["ResolvedMention", "normalize_surface", "resolve_mentions"]
