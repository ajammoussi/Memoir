"""Structure-aware chunking with deterministic contextual prefixes.

Invariants:
  * 0 <= overlap_tokens < max_tokens (raises ValueError otherwise)
  * every chunk has token_count > 0 and non-empty text
  * tables/code/lists are only split when they exceed max_tokens
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Protocol

from app.ingestion.extractors.base import Block, ParsedDocument

SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
MIN_CHUNK_TOKENS = 40
FLUSH_ON_HEADING_TOKENS = 180


class Tokenizer(Protocol):
    def count(self, text: str) -> int: ...


class TiktokenTokenizer:
    def __init__(self) -> None:
        self._encoding = None
        self._fallback = HeuristicTokenizer()

    def count(self, text: str) -> int:
        if self._encoding is None:
            try:
                import tiktoken

                self._encoding = tiktoken.get_encoding("cl100k_base")
            except Exception:
                self._encoding = False
        if self._encoding is False:
            return self._fallback.count(text)
        return len(self._encoding.encode(text))


class HeuristicTokenizer:
    def count(self, text: str) -> int:
        return max(1, (len(text) + 3) // 4)


TIKTOKEN: Tokenizer = TiktokenTokenizer()


@dataclass(frozen=True)
class ChunkDraft:
    chunk_index: int
    text: str
    embed_text: str
    content_hash: str
    token_count: int
    char_start: int
    char_end: int
    page_start: int | None
    page_end: int | None
    section_path: tuple[str, ...]
    metadata: dict = field(default_factory=dict)


@dataclass
class _Segment:
    text: str
    char_start: int
    char_end: int
    kind: str
    page: int | None
    section_path: tuple[str, ...]
    tokens: int


def _split_oversized(text: str, tokenizer: Tokenizer, max_tokens: int) -> list[str]:
    if tokenizer.count(text) <= max_tokens:
        return [text]
    pieces: list[str] = []
    for sentence in SENTENCE_SPLIT_RE.split(text):
        if tokenizer.count(sentence) <= max_tokens:
            pieces.append(sentence)
            continue
        words = sentence.split()
        buffer: list[str] = []
        for word in words:
            candidate = " ".join([*buffer, word])
            if buffer and tokenizer.count(candidate) > max_tokens:
                pieces.append(" ".join(buffer))
                buffer = [word]
            else:
                buffer.append(word)
        if buffer:
            pieces.append(" ".join(buffer))
    return [p for p in pieces if p.strip()]


def _segments_from_block(block: Block, tokenizer: Tokenizer, max_tokens: int) -> list[_Segment]:
    text = block.text.strip()
    if not text:
        return []
    parts = [text]
    if block.kind in {"paragraph", "caption", "transcript", "heading"}:
        parts = _split_oversized(text, tokenizer, max_tokens)
    elif block.kind in {"table", "code", "list"}:
        if tokenizer.count(text) > max_tokens:
            lines = text.splitlines()
            header = lines[0] if block.kind == "table" and lines else ""
            buffer: list[str] = []
            for line in lines[1:] if header else lines:
                candidate_lines = [*buffer, line]
                candidate = header + "\n" + "\n".join(candidate_lines) if header else "\n".join(candidate_lines)
                if buffer and tokenizer.count(candidate) > max_tokens:
                    body = header + "\n" + "\n".join(buffer) if header else "\n".join(buffer)
                    parts.append(body)
                    buffer = [line]
                else:
                    buffer.append(line)
            if buffer:
                parts.append(header + "\n" + "\n".join(buffer) if header else "\n".join(buffer))
            parts = parts[1:] if parts and parts[0] == text else parts
    segments: list[_Segment] = []
    offset = block.char_start
    for part in parts:
        clean = part.strip()
        if not clean:
            continue
        segments.append(
            _Segment(
                text=clean,
                char_start=offset,
                char_end=offset + len(clean),
                kind=block.kind,
                page=block.page,
                section_path=block.section_path,
                tokens=max(1, tokenizer.count(clean)),
            )
        )
        offset += len(clean) + 2
    return segments


def _context_prefix(title: str, modality: str, section_path: tuple[str, ...], page: int | None) -> str:
    lines = [f'Document: "{title}" ({modality}).']
    if section_path:
        lines.append(f"Section: {' > '.join(section_path)}.")
    if page is not None:
        lines.append(f"Page: {page}.")
    return "\n".join(lines) + "\n---\n"


def chunk_document(
    doc: ParsedDocument,
    *,
    title: str | None = None,
    modality: str = "text",
    max_tokens: int = 500,
    overlap_tokens: int = 60,
    tokenizer: Tokenizer | None = None,
) -> list[ChunkDraft]:
    if not 0 <= overlap_tokens < max_tokens:
        raise ValueError(f"overlap_tokens must satisfy 0 <= overlap < max_tokens, got {overlap_tokens}/{max_tokens}")
    if max_tokens <= 0:
        raise ValueError("max_tokens must be positive")
    tokenizer = tokenizer or TIKTOKEN
    doc_title = title or str(doc.metadata.get("title") or doc.metadata.get("source") or "Untitled")

    segments: list[_Segment] = []
    for block in doc.blocks:
        segments.extend(_segments_from_block(block, tokenizer, max_tokens))
    if not segments:
        return []

    chunks: list[ChunkDraft] = []
    current: list[_Segment] = []
    current_tokens = 0

    def flush() -> None:
        nonlocal current, current_tokens
        if not current:
            return
        text = "\n\n".join(seg.text for seg in current).strip()
        if not text:
            current, current_tokens = [], 0
            return
        page_start = next((s.page for s in current if s.page is not None), None)
        page_end = next((s.page for s in reversed(current) if s.page is not None), None)
        section = next((s.section_path for s in reversed(current) if s.section_path), ())
        prefix = _context_prefix(doc_title, modality, section, page_start)
        index = len(chunks)
        chunks.append(
            ChunkDraft(
                chunk_index=index,
                text=text,
                embed_text=prefix + text,
                content_hash=hashlib.sha256(text.encode("utf-8")).hexdigest(),
                token_count=max(1, tokenizer.count(text)),
                char_start=current[0].char_start,
                char_end=current[-1].char_end,
                page_start=page_start,
                page_end=page_end,
                section_path=section,
                metadata={
                    "kinds": sorted({s.kind for s in current}),
                    "segments": len(current),
                },
            )
        )
        if overlap_tokens and len(current) > 1:
            carry: list[_Segment] = []
            carry_tokens = 0
            for seg in reversed(current):
                if carry_tokens + seg.tokens > overlap_tokens:
                    break
                carry.insert(0, seg)
                carry_tokens += seg.tokens
            if len(carry) == len(current):
                carry = carry[1:]
                carry_tokens = sum(s.tokens for s in carry)
            current = carry
            current_tokens = carry_tokens
        else:
            current, current_tokens = [], 0

    for segment in segments:
        if segment.kind == "heading" and current_tokens >= FLUSH_ON_HEADING_TOKENS:
            flush()
        if current and current_tokens + segment.tokens > max_tokens:
            flush()
        if segment.tokens > max_tokens:
            for piece in _split_oversized(segment.text, tokenizer, max_tokens):
                current.append(
                    _Segment(
                        text=piece,
                        char_start=segment.char_start,
                        char_end=segment.char_start + len(piece),
                        kind=segment.kind,
                        page=segment.page,
                        section_path=segment.section_path,
                        tokens=max(1, tokenizer.count(piece)),
                    )
                )
                flush()
            continue
        current.append(segment)
        current_tokens += segment.tokens
        if current_tokens >= max_tokens:
            flush()
    flush()

    # Drop empty chunks and renumber deterministically.
    cleaned: list[ChunkDraft] = []
    for draft in chunks:
        if not draft.text.strip() or draft.token_count <= 0:
            continue
        cleaned.append(
            ChunkDraft(
                chunk_index=len(cleaned),
                text=draft.text,
                embed_text=draft.embed_text,
                content_hash=draft.content_hash,
                token_count=draft.token_count,
                char_start=draft.char_start,
                char_end=draft.char_end,
                page_start=draft.page_start,
                page_end=draft.page_end,
                section_path=draft.section_path,
                metadata=draft.metadata,
            )
        )
    assert all(0 <= c.char_start <= c.char_end for c in cleaned)
    return cleaned


__all__ = [
    "MIN_CHUNK_TOKENS",
    "TIKTOKEN",
    "ChunkDraft",
    "HeuristicTokenizer",
    "TiktokenTokenizer",
    "Tokenizer",
    "chunk_document",
]
