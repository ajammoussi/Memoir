"""Relation extraction: structured LLM output plus high-precision rules."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass

from app.domain.enums import PREDICATES, Predicate
from app.llm.ollama import OllamaClient
from app.llm.schemas import RelationsSchema

log = logging.getLogger("memoir.relations")

MAX_RELATIONS_PER_CHUNK = 12
MAX_LLM_CHUNKS_PER_DOC = 40
MAX_LLM_CALLS_PER_REBUILD = 5000

PROMPT = (
    "Extract typed relations between entities that both appear verbatim in the chunk. "
    "Use only these predicates: "
    + ", ".join(PREDICATES)
    + ". Subject and object must be exact substrings of the chunk. "
    "Skip generic or speculative relations; RELATED_TO only when the text states a real connection "
    "and you are at least 60% confident. Return JSON matching the schema."
)

_RULE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?P<s>[A-Z][\w .&-]{1,40}?)\s+uses?\s+(?P<o>[A-Z][\w .&-]{1,40})"), Predicate.USES.value),
    (
        re.compile(r"(?P<s>[A-Z][\w .&-]{1,40}?)\s+depends on\s+(?P<o>[A-Z][\w .&-]{1,40})"),
        Predicate.DEPENDS_ON.value,
    ),
    (
        re.compile(r"(?P<s>[A-Z][\w .&-]{1,40}?)\s+is part of\s+(?P<o>[A-Z][\w .&-]{1,40})"),
        Predicate.PART_OF.value,
    ),
    (
        re.compile(r"(?P<s>[A-Z][\w .&-]{1,40}?)\s+(?:was|is) (?:authored|written) by\s+(?P<o>[A-Z][\w .&-]{1,40})"),
        Predicate.AUTHORED_BY.value,
    ),
    (
        re.compile(r"(?P<s>[A-Z][\w .&-]{1,40}?)\s+contradicts\s+(?P<o>[A-Z][\w .&-]{1,40})"),
        Predicate.CONTRASTS_WITH.value,
    ),
)


@dataclass(frozen=True)
class RawRelation:
    subject: str
    predicate: str
    predicate_raw: str
    object: str
    confidence: float
    extractor: str
    evidence: str


def _clean(surface: str) -> str:
    return surface.strip(" \t\r\n.,;:!?\"'()[]{}<>")


def rule_relations(text: str, known_surfaces: set[str]) -> list[RawRelation]:
    lowered = {s.casefold() for s in known_surfaces}
    out: list[RawRelation] = []
    for pattern, predicate in _RULE_PATTERNS:
        for match in pattern.finditer(text):
            subject = _clean(match.group("s"))
            obj = _clean(match.group("o"))
            if len(subject) < 2 or len(obj) < 2 or subject.casefold() == obj.casefold():
                continue
            if subject.casefold() not in lowered or obj.casefold() not in lowered:
                continue
            out.append(
                RawRelation(
                    subject=subject,
                    predicate=predicate,
                    predicate_raw=match.group(0).strip(),
                    object=obj,
                    confidence=0.85,
                    extractor="rule",
                    evidence=_sentence_around(text, match.start(), match.end()),
                )
            )
    return out[:MAX_RELATIONS_PER_CHUNK]


def _sentence_around(text: str, start: int, end: int) -> str:
    left = max(text.rfind(". ", 0, start), text.rfind("\n", 0, start))
    right_candidates = [pos for pos in (text.find(". ", end), text.find("\n", end)) if pos >= 0]
    right = min(right_candidates) + 1 if right_candidates else min(len(text), end + 160)
    return text[max(left + 1, 0) : right].strip()[:400]


def _map_predicate(raw: str) -> str | None:
    candidate = raw.strip().upper().replace(" ", "_").replace("-", "_")
    if candidate in PREDICATES:
        return candidate
    synonyms = {
        "USE": Predicate.USES.value,
        "UTILIZES": Predicate.USES.value,
        "LEVERAGES": Predicate.USES.value,
        "DEPENDS": Predicate.DEPENDS_ON.value,
        "REQUIRES": Predicate.DEPENDS_ON.value,
        "CONTAINS": Predicate.PART_OF.value,
        "PART_OF_": Predicate.PART_OF.value,
        "AUTHORED": Predicate.AUTHORED_BY.value,
        "WRITTEN_BY": Predicate.AUTHORED_BY.value,
        "CONTRASTS": Predicate.CONTRASTS_WITH.value,
        "CONTRADICTS": Predicate.CONTRASTS_WITH.value,
        "EVALUATED_BY": Predicate.EVALUATES.value,
        "MEASURED_BY": Predicate.MEASURES.value,
        "CAUSED_BY": Predicate.CAUSES.value,
        "PRECEDED_BY": Predicate.PRECEDES.value,
    }
    return synonyms.get(candidate)


def validate_relations(
    text: str, raw_items: list[RawRelation], known_surfaces: set[str]
) -> list[RawRelation]:
    lowered_text = text.casefold()
    lowered_surfaces = {s.casefold() for s in known_surfaces}
    kept: list[RawRelation] = []
    seen: set[tuple[str, str, str]] = set()
    for item in raw_items:
        predicate = _map_predicate(item.predicate)
        if predicate is None:
            continue
        subject, obj = _clean(item.subject), _clean(item.object)
        if subject.casefold() == obj.casefold() or len(subject) < 2 or len(obj) < 2:
            continue
        if subject.casefold() not in lowered_text or obj.casefold() not in lowered_text:
            continue
        if subject.casefold() not in lowered_surfaces or obj.casefold() not in lowered_surfaces:
            continue
        if predicate == Predicate.RELATED_TO.value and item.confidence < 0.6:
            continue
        key = (subject.casefold(), predicate, obj.casefold())
        if key in seen:
            continue
        seen.add(key)
        kept.append(
            RawRelation(
                subject=subject,
                predicate=predicate,
                predicate_raw=item.predicate_raw or item.predicate,
                object=obj,
                confidence=max(0.0, min(1.0, item.confidence)),
                extractor=item.extractor,
                evidence=item.evidence,
            )
        )
        if len(kept) >= MAX_RELATIONS_PER_CHUNK:
            break
    return kept


async def llm_relations(
    llm: OllamaClient,
    text: str,
    known_surfaces: set[str],
    *,
    model: str,
    prompt_version: str,
    cache=None,
) -> list[RawRelation]:
    key = f"relations:{hashlib.sha256((prompt_version + model + text).encode()).hexdigest()[:40]}"
    if cache is not None:
        cached = await cache.get(key)
        if cached and isinstance(cached.get("relations"), list):
            return [
                RawRelation(**item) for item in cached["relations"] if isinstance(item, dict)
            ]
    try:
        data = await llm.chat_json(
            [
                {"role": "system", "content": PROMPT},
                {"role": "user", "content": f"<chunk>\n{text[:4000]}\n</chunk>"},
            ],
            schema=RelationsSchema.model_json_schema(),
            temperature=0.0,
        )
    except Exception as exc:
        log.warning("LLM relation extraction failed: %s", exc)
        return []
    raw_items = [
        RawRelation(
            subject=str(item.get("subject", "")),
            predicate=str(item.get("predicate", "")),
            predicate_raw=str(item.get("predicate", "")),
            object=str(item.get("object", "")),
            confidence=float(item.get("confidence", 0.5)),
            extractor="llm",
            evidence=str(item.get("evidence", ""))[:400],
        )
        for item in data.get("relations", [])
        if isinstance(item, dict)
    ]
    kept = validate_relations(text, raw_items, known_surfaces)
    if cache is not None and kept:
        await cache.set(
            key, {"relations": [item.__dict__ for item in kept]}, ttl_seconds=60 * 60 * 24 * 30
        )
    return kept


def relation_density(entity_count: int, token_count: int) -> float:
    return entity_count / max(1, token_count)


__all__ = [
    "MAX_LLM_CALLS_PER_REBUILD",
    "MAX_LLM_CHUNKS_PER_DOC",
    "MAX_RELATIONS_PER_CHUNK",
    "PROMPT",
    "RawRelation",
    "llm_relations",
    "relation_density",
    "rule_relations",
    "validate_relations",
]
