"""Action-item extraction with evidence quotes, dedupe and rule fallback."""

from __future__ import annotations

import hashlib
import logging
import re
from dataclasses import dataclass
from datetime import date

from app.domain.enums import ActionKind
from app.domain.models import ChunkRecord
from app.llm.ollama import OllamaClient
from app.llm.schemas import ActionsSchema

log = logging.getLogger("memoir.actions")

MAX_ACTIONS_PER_DOC = 10
MAX_LLM_CHUNKS = 10
MAX_LLM_CALLS_PER_REBUILD = 500

PROMPT = (
    "Extract actionable items from the workspace document: tasks, deadlines, decisions, "
    "follow-ups and commitments. Every item must include an evidence_quote that is an exact "
    "substring of the provided text. Use ISO dates (YYYY-MM-DD) when a date is stated; otherwise "
    "due_date is null. Do not invent tasks that are not in the text. Return JSON matching the schema."
)

_SIGNAL_RE = re.compile(
    r"(todo|to-do|action item|deadline|follow[ -]?up|decided to|decision:|by \d|due )", re.I
)

_DATE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(\d{4}-\d{2}-\d{2})\b"), "%Y-%m-%d"),
    (re.compile(r"\b(\d{1,2}/\d{1,2}/\d{4})\b"), "%m/%d/%Y"),
    (
        re.compile(
            r"\b((?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{1,2},?\s+\d{4})\b",
            re.I,
        ),
        "%B %d, %Y",
    ),
    (
        re.compile(r"\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?\s+\d{4})\b", re.I),
        "%d %B %Y",
    ),
)


@dataclass(frozen=True)
class ActionDraft:
    text: str
    kind: str
    due_date: date | None
    owner: str | None
    evidence_quote: str
    confidence: float
    extractor: str
    chunk_id: object | None = None


def parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    raw = raw.strip()
    for pattern, fmt in _DATE_PATTERNS:
        match = pattern.search(raw)
        if not match:
            continue
        candidate = match.group(1).replace(".", "")
        for attempt in (candidate, candidate.replace(",", "")):
            try:
                from datetime import datetime

                return datetime.strptime(attempt, fmt.replace(",", "")).date()
            except ValueError:
                continue
    return None


def _sentence(text: str, start: int, end: int) -> str:
    left = max(text.rfind(". ", 0, start), text.rfind("\n", 0, start))
    right_candidates = [pos for pos in (text.find(". ", end), text.find("\n", end)) if pos >= 0]
    right = min(right_candidates) + 1 if right_candidates else min(len(text), end + 200)
    return text[max(left + 1, 0) : right].strip()


def _classify(sentence: str) -> str:
    lowered = sentence.lower()
    if "deadline" in lowered or re.search(r"\bby \d", lowered) or re.search(r"\bdue\b", lowered):
        return ActionKind.DEADLINE.value
    if "decided" in lowered or "decision" in lowered:
        return ActionKind.DECISION.value
    if "follow up" in lowered or "follow-up" in lowered:
        return ActionKind.FOLLOW_UP.value
    if "commit" in lowered or "will send" in lowered or "will share" in lowered:
        return ActionKind.COMMITMENT.value
    return ActionKind.TASK.value


def rule_actions(chunks: list[ChunkRecord]) -> list[ActionDraft]:
    drafts: list[ActionDraft] = []
    for chunk in chunks:
        text = chunk.text
        for match in _SIGNAL_RE.finditer(text):
            sentence = _sentence(text, match.start(), match.end())
            if len(sentence) < 8:
                continue
            cleaned = re.sub(r"^[-*\s\[\]xX]*", "", sentence).strip()
            cleaned = re.sub(r"^(TODO|TO-DO|Action item|Deadline|Decision|Follow[- ]?up):?\s*", "", cleaned, flags=re.I)
            if len(cleaned) < 4:
                continue
            drafts.append(
                ActionDraft(
                    text=cleaned[:300],
                    kind=_classify(sentence),
                    due_date=parse_date(sentence),
                    owner=None,
                    evidence_quote=sentence[:400],
                    confidence=0.6,
                    extractor="rule",
                    chunk_id=chunk.id,
                )
            )
    return drafts


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.casefold().strip().encode()).hexdigest()


def validate_actions(
    drafts: list[ActionDraft], sources: dict[object, str], summary: str
) -> list[ActionDraft]:
    kept: list[ActionDraft] = []
    seen: set[str] = set()
    for draft in drafts:
        quote = draft.evidence_quote.strip()
        if not quote:
            continue
        haystack = ""
        if draft.chunk_id is not None and draft.chunk_id in sources:
            haystack = sources[draft.chunk_id]
        if not haystack or quote.casefold() not in haystack.casefold():
            if quote.casefold() not in summary.casefold():
                continue
        text = re.sub(r"\s+", " ", draft.text).strip()
        if len(text) < 4:
            continue
        digest = _hash_text(text)
        if digest in seen:
            continue
        seen.add(digest)
        kind = draft.kind if draft.kind in {k.value for k in ActionKind} else ActionKind.TASK.value
        kept.append(
            ActionDraft(
                text=text[:400],
                kind=kind,
                due_date=draft.due_date or parse_date(quote),
                owner=draft.owner,
                evidence_quote=quote[:400],
                confidence=max(0.0, min(1.0, draft.confidence)),
                extractor=draft.extractor,
                chunk_id=draft.chunk_id,
            )
        )
        if len(kept) >= MAX_ACTIONS_PER_DOC:
            break
    return kept


async def llm_actions(
    llm: OllamaClient,
    chunks: list[ChunkRecord],
    summary: str,
    *,
    model: str,
    prompt_version: str,
    cache=None,
) -> list[ActionDraft]:
    signal_chunks = [chunk for chunk in chunks if _SIGNAL_RE.search(chunk.text)][:MAX_LLM_CHUNKS]
    if not signal_chunks:
        return []
    digest = hashlib.sha256(
        (prompt_version + model + summary + "".join(c.content_hash for c in signal_chunks)).encode()
    ).hexdigest()[:40]
    key = f"actions:{digest}"
    if cache is not None:
        cached = await cache.get(key)
        if cached and isinstance(cached.get("actions"), list):
            out = []
            for item in cached["actions"]:
                if not isinstance(item, dict):
                    continue
                out.append(
                    ActionDraft(
                        text=item.get("text", ""),
                        kind=item.get("kind", ActionKind.TASK.value),
                        due_date=parse_date(item.get("due_date")),
                        owner=item.get("owner"),
                        evidence_quote=item.get("evidence_quote", ""),
                        confidence=float(item.get("confidence", 0.6)),
                        extractor="llm",
                        chunk_id=item.get("chunk_id"),
                    )
                )
            return out
    body = "\n\n".join(
        f"<chunk id={chunk.id!s}>\n{chunk.text[:2500]}\n</chunk>" for chunk in signal_chunks
    )
    try:
        data = await llm.chat_json(
            [
                {"role": "system", "content": PROMPT},
                {
                    "role": "user",
                    "content": f"<summary>\n{summary}\n</summary>\n\n{body}",
                },
            ],
            schema=ActionsSchema.model_json_schema(),
            temperature=0.0,
        )
    except Exception as exc:
        log.warning("LLM action extraction failed: %s", exc)
        return []
    chunk_by_id = {str(chunk.id): chunk.id for chunk in signal_chunks}
    drafts: list[ActionDraft] = []
    for item in data.get("actions", []):
        if not isinstance(item, dict):
            continue
        quote = str(item.get("evidence_quote", ""))
        source_chunk = next(
            (
                chunk.id
                for chunk in signal_chunks
                if quote and quote.casefold() in chunk.text.casefold()
            ),
            None,
        )
        drafts.append(
            ActionDraft(
                text=str(item.get("text", "")),
                kind=str(item.get("kind", ActionKind.TASK.value)),
                due_date=parse_date(item.get("due_date")),
                owner=item.get("owner"),
                evidence_quote=quote,
                confidence=float(item.get("confidence", 0.7)),
                extractor="llm",
                chunk_id=source_chunk,
            )
        )
    del chunk_by_id
    if cache is not None and drafts:
        await cache.set(
            key,
            {
                "actions": [
                    {
                        "text": d.text,
                        "kind": d.kind,
                        "due_date": d.due_date.isoformat() if d.due_date else None,
                        "owner": d.owner,
                        "evidence_quote": d.evidence_quote,
                        "confidence": d.confidence,
                        "chunk_id": str(d.chunk_id) if d.chunk_id else None,
                    }
                    for d in drafts
                ]
            },
            ttl_seconds=60 * 60 * 24 * 30,
        )
    return drafts


async def extract_actions(
    *,
    llm: OllamaClient,
    chunks: list[ChunkRecord],
    summary: str,
    model: str,
    prompt_version: str,
    cache=None,
) -> list[ActionDraft]:
    drafts = await llm_actions(
        llm, chunks, summary, model=model, prompt_version=prompt_version, cache=cache
    )
    drafts.extend(rule_actions(chunks))
    sources = {chunk.id: chunk.text for chunk in chunks}
    return validate_actions(drafts, sources, summary)


__all__ = [
    "MAX_ACTIONS_PER_DOC",
    "ActionDraft",
    "extract_actions",
    "llm_actions",
    "parse_date",
    "rule_actions",
    "validate_actions",
]
