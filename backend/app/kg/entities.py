"""Entity mention extraction: GLiNER zero-shot NER plus high-precision regex."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from app.domain.enums import ENTITY_TYPES, EntityType

log = logging.getLogger("memoir.entities")

GLINER_MODEL = "gliner-community/gliner_small-v2.5"
GLINER_THRESHOLD = 0.35

_model = None
_model_failed = False
_STOPWORDS = {
    "the", "and", "for", "with", "this", "that", "from", "into", "over", "under", "then",
    "than", "also", "when", "where", "which", "will", "have", "has", "are", "was", "were",
}

_REGEX_PATTERNS: tuple[tuple[str, re.Pattern[str], float], ...] = (
    (
        EntityType.METRIC.value,
        re.compile(r"(?:[$€£]\s?\d[\d,.]*(?:\s?(?:k|m|bn|million|billion))?|\b\d+(?:\.\d+)?\s?%)", re.I),
        0.95,
    ),
    (
        EntityType.DOCUMENT.value,
        re.compile(r"\b[\w][\w\-./]*\.(?:pdf|md|docx|pptx|xlsx|csv|txt|json|yaml|yml)\b", re.I),
        0.95,
    ),
    (
        EntityType.DOCUMENT.value,
        re.compile(r"https?://[^\s)>\]]+", re.I),
        0.9,
    ),
)


@dataclass(frozen=True)
class MentionDraft:
    surface: str
    type: str
    char_start: int
    char_end: int
    confidence: float
    extractor: str


def _gliner():
    global _model, _model_failed
    if _model_failed:
        return None
    if _model is None:
        try:
            from gliner import GLiNER

            _model = GLiNER.from_pretrained(GLINER_MODEL)
        except Exception as exc:
            log.warning("GLiNER unavailable (%s); using regex fallback", exc)
            _model_failed = True
            return None
    return _model


def gliner_mentions(text: str) -> list[MentionDraft]:
    model = _gliner()
    if model is None:
        return []
    try:
        entities = model.predict_entities(text[:8000], ENTITY_TYPES, threshold=GLINER_THRESHOLD)
    except Exception as exc:
        log.warning("GLiNER inference failed: %s", exc)
        return []
    out: list[MentionDraft] = []
    for item in entities:
        surface = (item.get("text") or "").strip()
        label = item.get("label") or ""
        if label not in ENTITY_TYPES:
            continue
        out.append(
            MentionDraft(
                surface=surface,
                type=label,
                char_start=int(item.get("start", 0)),
                char_end=int(item.get("end", 0)),
                confidence=float(item.get("score", 0.5)),
                extractor="gliner",
            )
        )
    return out


def regex_mentions(text: str) -> list[MentionDraft]:
    out: list[MentionDraft] = []
    for entity_type, pattern, confidence in _REGEX_PATTERNS:
        for match in pattern.finditer(text):
            out.append(
                MentionDraft(
                    surface=match.group(0),
                    type=entity_type,
                    char_start=match.start(),
                    char_end=match.end(),
                    confidence=confidence,
                    extractor="rule",
                )
            )
    return out


def _acceptable(surface: str) -> bool:
    clean = surface.strip()
    if len(clean) < 2 or len(clean) > 80:
        return False
    if clean.lower() in _STOPWORDS:
        return False
    if clean.replace(".", "").replace(",", "").isdigit():
        return False
    if "\n" in clean:
        return False
    return True


def merge_mentions(text: str, drafts: list[MentionDraft]) -> list[MentionDraft]:
    """Deduplicate overlapping spans, preferring the higher-confidence extractor."""
    ordered = sorted(drafts, key=lambda d: (d.char_start, -d.confidence, d.char_end))
    kept: list[MentionDraft] = []
    for draft in ordered:
        if not _acceptable(draft.surface):
            continue
        if draft.char_end <= draft.char_start:
            continue
        overlaps = [
            other
            for other in kept
            if not (draft.char_end <= other.char_start or draft.char_start >= other.char_end)
        ]
        if overlaps:
            best = max(overlaps, key=lambda d: d.confidence)
            if best.confidence >= draft.confidence:
                continue
            kept = [other for other in kept if other not in overlaps]
        kept.append(draft)
    return kept


def extract_mentions(text: str, *, use_gliner: bool = True) -> list[MentionDraft]:
    drafts = regex_mentions(text)
    if use_gliner:
        drafts.extend(gliner_mentions(text))
    return merge_mentions(text, drafts)


__all__ = [
    "GLINER_MODEL",
    "MentionDraft",
    "extract_mentions",
    "gliner_mentions",
    "merge_mentions",
    "regex_mentions",
]
