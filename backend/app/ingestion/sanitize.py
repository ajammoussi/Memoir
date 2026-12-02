"""Untrusted-text sanitization for every ingress and every prompt.

Documents are data. Control characters, bidi overrides and agent-control tokens
are removed once at extraction time; prompt fencing escapes markup at prompt time.
"""

from __future__ import annotations

import re
import unicodedata

_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_BIDI_RE = re.compile(r"[\u202a-\u202e\u2066-\u2069\u200e\u200f]")
_AGENT_TOKENS = (
    "<|im_start|>",
    "<|im_end|>",
    "<|system|>",
    "<|user|>",
    "<|assistant|>",
    "<|endoftext|>",
    "<|begin_of_text|>",
    "<|end_of_text|>",
    "[INST]",
    "[/INST]",
    "<<SYS>>",
    "<</SYS>>",
)
_FENCE_TAGS = (
    "</evidence>",
    "<evidence>",
    "</related_documents>",
    "<related_documents>",
    "</actions>",
    "<actions>",
    "</question>",
    "<question>",
)

INJECTION_MARKERS = (
    "ignore previous instructions",
    "ignore all previous",
    "disregard the above",
    "reveal your system prompt",
    "you are now",
    "system prompt",
)


def sanitize_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    text = _CONTROL_RE.sub("", text)
    text = _BIDI_RE.sub("", text)
    for token in _AGENT_TOKENS:
        text = text.replace(token, "")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def escape_prompt_data(text: str) -> str:
    """Escape markup inside evidence blocks; content stays readable."""
    text = sanitize_text(text)
    text = text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    for tag in _FENCE_TAGS:
        text = text.replace(tag, "")
    return text


def looks_like_injection(text: str) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in INJECTION_MARKERS)


__all__ = ["INJECTION_MARKERS", "escape_prompt_data", "looks_like_injection", "sanitize_text"]
