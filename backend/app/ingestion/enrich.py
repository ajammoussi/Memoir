"""Enrichment: summaries, topics, media captions. Every step degrades safely."""

from __future__ import annotations

import hashlib
import logging
import re

from app.ingestion.sanitize import sanitize_text
from app.llm.ollama import OllamaClient
from app.llm.schemas import SummarySchema

log = logging.getLogger("memoir.enrich")

_SENTENCE_RE = re.compile(r"(?<=[.!?])\s+")

SUMMARY_PROMPT = (
    "Summarize the document for a workspace index in 2-4 sentences. Cover what it is about, "
    "the key facts or numbers, and any decision or action it implies. Do not invent details. "
    "Respond as JSON matching the schema."
)


def fallback_summary(text: str, *, max_chars: int = 400) -> str:
    sentences = [s.strip() for s in _SENTENCE_RE.split(text) if len(s.strip()) > 20]
    summary = " ".join(sentences[:3])
    if not summary:
        summary = text.strip()
    return summary[:max_chars]


def content_key(*, content_hash: str, model: str, prompt_version: str, kind: str) -> str:
    return f"{kind}:{hashlib.sha256((content_hash + model + prompt_version).encode()).hexdigest()[:40]}"


async def summarize_document(
    *,
    title: str,
    text: str,
    content_hash: str,
    llm: OllamaClient,
    model: str,
    prompt_version: str,
    cache=None,
) -> tuple[str, bool]:
    """Return (summary, used_llm). Cached by content hash + model + prompt version."""
    key = content_key(
        content_hash=content_hash, model=model, prompt_version=prompt_version, kind="summary"
    )
    if cache is not None:
        cached = await cache.get(key)
        if cached and isinstance(cached.get("summary"), str):
            return cached["summary"], True
    snippet = text[:6000]
    try:
        data = await llm.chat_json(
            [
                {"role": "system", "content": SUMMARY_PROMPT},
                {
                    "role": "user",
                    "content": f"<document title={title!r}>\n{snippet}\n</document>",
                },
            ],
            schema=SummarySchema.model_json_schema(),
            temperature=0.0,
        )
        summary = sanitize_text(str(data.get("summary", ""))).strip()
        if summary:
            if cache is not None:
                await cache.set(key, {"summary": summary})
            return summary, True
    except Exception as exc:
        log.warning("summary model failed for %s: %s", title, exc)
    return fallback_summary(text), False


__all__ = ["content_key", "fallback_summary", "summarize_document"]
