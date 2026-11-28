"""Extractor contract: normalized blocks with provenance."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.ingestion.sanitize import sanitize_text

BlockKind = Literal["heading", "paragraph", "list", "table", "code", "caption", "transcript"]


@dataclass(frozen=True)
class Block:
    kind: BlockKind
    text: str
    char_start: int
    char_end: int
    page: int | None = None
    section_path: tuple[str, ...] = ()
    metadata: dict = field(default_factory=dict)


@dataclass(frozen=True)
class ParsedDocument:
    text: str
    blocks: tuple[Block, ...]
    metadata: dict
    warnings: tuple[str, ...] = ()
    partial: bool = False


@dataclass
class ExtractContext:
    """Optional services an extractor may use (model calls are cached by caller)."""

    caption: Any = None  # async (data: bytes, mime: str) -> str | None
    ocr_enabled: bool = True
    vlm_enabled: bool = True
    max_chars: int = 5_000_000
    whisper_model: str = "base.en"
    whisper_device: str = "cpu"


EMPTY = ParsedDocument(text="", blocks=(), metadata={}, warnings=("no_text",), partial=True)


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_text_file(path: Path, *, max_chars: int = 5_000_000) -> tuple[str, tuple[str, ...], bool]:
    raw = path.read_bytes()
    for encoding in ("utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            text = raw.decode(encoding)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("utf-8", errors="replace")
    text = sanitize_text(text)
    warnings: list[str] = []
    partial = False
    if len(text) > max_chars:
        text = text[:max_chars]
        warnings.append("truncated")
        partial = True
    return text, tuple(warnings), partial


def blocks_from_plain_text(
    text: str,
    *,
    base_offset: int = 0,
    page: int | None = None,
    section_path: tuple[str, ...] = (),
) -> list[Block]:
    """Split on blank lines, tracking character offsets against `text`."""
    blocks: list[Block] = []
    cursor = 0
    for chunk in text.split("\n\n"):
        stripped = chunk.strip("\n")
        if not stripped.strip():
            cursor += len(chunk) + 2
            continue
        start = text.find(stripped, cursor)
        if start < 0:
            start = cursor
        end = start + len(stripped)
        cursor = end
        blocks.append(
            Block(
                kind="paragraph",
                text=sanitize_text(stripped).strip(),
                char_start=base_offset + start,
                char_end=base_offset + end,
                page=page,
                section_path=section_path,
            )
        )
    return [b for b in blocks if b.text]


def markdown_blocks(text: str) -> list[Block]:
    """Heading-aware block split for markdown/text that has no format metadata."""
    blocks: list[Block] = []
    section: list[str] = []
    cursor = 0
    pending: list[str] = []
    pending_start = 0

    def flush(end: int, page: int | None = None) -> None:
        nonlocal pending, pending_start
        body = "\n".join(pending).strip()
        if body:
            kind: BlockKind = "paragraph"
            if body.lstrip().startswith("```"):
                kind = "code"
            elif all(line.lstrip().startswith(("- ", "* ", "1. ")) for line in body.splitlines() if line.strip()):
                kind = "list"
            blocks.append(
                Block(
                    kind=kind,
                    text=body,
                    char_start=pending_start,
                    char_end=end,
                    section_path=tuple(section),
                )
            )
        pending = []

    for raw_line in text.splitlines(keepends=True):
        line = raw_line.rstrip("\n")
        line_start = cursor
        cursor += len(raw_line)
        stripped = line.strip()
        if stripped.startswith("#"):
            flush(line_start)
            level = len(stripped) - len(stripped.lstrip("#"))
            title = stripped.lstrip("#").strip()
            section = [*section[: level - 1], title]
            blocks.append(
                Block(
                    kind="heading",
                    text=title,
                    char_start=line_start,
                    char_end=line_start + len(line),
                    section_path=tuple(section),
                )
            )
            continue
        if not stripped:
            flush(line_start)
            continue
        if not pending:
            pending_start = line_start
        pending.append(line)
    flush(cursor)
    return blocks


def build_parsed(
    *,
    text: str,
    blocks: list[Block],
    metadata: dict,
    warnings: list[str] | tuple[str, ...] = (),
    partial: bool = False,
) -> ParsedDocument:
    clean_text = sanitize_text(text)
    clean_blocks = tuple(
        Block(
            kind=b.kind,
            text=sanitize_text(b.text),
            char_start=b.char_start,
            char_end=b.char_end,
            page=b.page,
            section_path=b.section_path,
            metadata=b.metadata,
        )
        for b in blocks
        if b.text.strip()
    )
    return ParsedDocument(
        text=clean_text,
        blocks=clean_blocks,
        metadata=metadata,
        warnings=tuple(warnings),
        partial=partial,
    )


__all__ = [
    "EMPTY",
    "Block",
    "BlockKind",
    "ExtractContext",
    "ParsedDocument",
    "blocks_from_plain_text",
    "build_parsed",
    "markdown_blocks",
    "read_text_file",
    "sha256_bytes",
]
