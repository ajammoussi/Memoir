"""Topic keywords for documents and collections (YAKE, deterministic)."""

from __future__ import annotations

import logging

from app.ingestion.sanitize import sanitize_text

log = logging.getLogger("memoir.topics")


def extract_topics(text: str, *, limit: int = 10) -> list[str]:
    if not text.strip():
        return []
    try:
        import yake

        extractor = yake.KeywordExtractor(lan="en", n=2, top=limit * 2, dedupLim=0.7)
        keywords = extractor.extract_keywords(text[:200_000])
    except Exception as exc:
        log.warning("YAKE failed: %s", exc)
        return []
    out: list[str] = []
    for keyword, _score in keywords:
        clean = sanitize_text(keyword).strip().lower()
        if len(clean) < 3 or clean in out:
            continue
        out.append(clean)
        if len(out) >= limit:
            break
    return out


__all__ = ["extract_topics"]
