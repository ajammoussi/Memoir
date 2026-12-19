"""Plain text, markdown, reStructuredText and source code."""

from __future__ import annotations

from pathlib import Path

from app.ingestion.extractors.base import (
    Block,
    ExtractContext,
    ParsedDocument,
    build_parsed,
    markdown_blocks,
    read_text_file,
)

CODE_SUFFIXES = {
    ".py", ".js", ".jsx", ".ts", ".tsx", ".java", ".go", ".rs", ".c", ".h", ".cpp", ".cs",
    ".rb", ".php", ".sh", ".ps1", ".sql", ".yaml", ".yml", ".toml", ".json", ".ini", ".cfg",
    ".css", ".scss", ".html",
}


def extract_text(path: Path, ctx: ExtractContext) -> ParsedDocument:
    text, warnings, partial = read_text_file(path, max_chars=ctx.max_chars)
    if not text.strip():
        return ParsedDocument(
            text="", blocks=(), metadata={"format": path.suffix}, warnings=("no_text",), partial=True
        )
    is_code = path.suffix.lower() in CODE_SUFFIXES
    if is_code:
        blocks = [
            Block(
                kind="code",
                text=text[: ctx.max_chars],
                char_start=0,
                char_end=len(text),
                metadata={"language": path.suffix.lstrip(".")},
            )
        ]
    else:
        blocks = markdown_blocks(text)
        if not blocks:
            from app.ingestion.extractors.base import blocks_from_plain_text

            blocks = blocks_from_plain_text(text)
    return build_parsed(
        text=text,
        blocks=blocks,
        metadata={"format": path.suffix.lower() or "text", "char_count": len(text)},
        warnings=warnings,
        partial=partial,
    )


__all__ = ["CODE_SUFFIXES", "extract_text"]
