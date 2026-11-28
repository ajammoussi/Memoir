"""Word and PowerPoint extraction preserving headings and slide provenance."""

from __future__ import annotations

import logging
from pathlib import Path

from app.ingestion.extractors.base import Block, ExtractContext, ParsedDocument, build_parsed

log = logging.getLogger("memoir.extract.office")


def table_to_markdown(rows: list[list[str]]) -> str:
    rows = [[(cell or "").replace("|", "\\|").strip() for cell in row] for row in rows if row]
    rows = [row for row in rows if any(cell for cell in row)]
    if not rows:
        return ""
    width = max(len(row) for row in rows)
    rows = [row + [""] * (width - len(row)) for row in rows]
    header = "| " + " | ".join(rows[0]) + " |"
    divider = "| " + " | ".join(["---"] * width) + " |"
    body = ["| " + " | ".join(row) + " |" for row in rows[1:]]
    return "\n".join([header, divider, *body])


def _docx_blocks(path: Path) -> list[Block]:
    from docx import Document
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    document = Document(str(path))
    blocks: list[Block] = []
    section: list[str] = []
    offset = 0

    def add(kind, text: str, *, section_path: list[str], metadata: dict | None = None) -> None:
        nonlocal offset
        clean = text.strip()
        if not clean:
            return
        blocks.append(
            Block(
                kind=kind,
                text=clean,
                char_start=offset,
                char_end=offset + len(clean),
                section_path=tuple(section_path),
                metadata=metadata or {},
            )
        )
        offset += len(clean) + 2

    for child in document.element.body.iterchildren():
        tag = child.tag.rsplit("}", 1)[-1]
        if tag == "p":
            paragraph = Paragraph(child, document)
            text = paragraph.text
            style = (paragraph.style.name or "").lower()
            if style.startswith("heading") or style == "title":
                level = 1
                digits = "".join(ch for ch in style if ch.isdigit())
                if digits:
                    level = int(digits)
                section = [*section[: max(0, level - 1)], text.strip() or "Untitled"]
                add("heading", text, section_path=section)
            elif text.strip():
                add("list" if style.startswith("list") else "paragraph", text, section_path=section)
        elif tag == "tbl":
            table = Table(child, document)
            rows = [[cell.text for cell in row.cells] for row in table.rows]
            add("table", table_to_markdown(rows), section_path=section)
    return blocks


def _pptx_blocks(path: Path) -> list[Block]:
    from pptx import Presentation

    presentation = Presentation(str(path))
    blocks: list[Block] = []
    offset = 0
    for index, slide in enumerate(presentation.slides, start=1):
        texts: list[str] = []
        title = ""
        for shape in slide.shapes:
            if not getattr(shape, "has_text_frame", False):
                continue
            text = (shape.text_frame.text or "").strip()
            if not text:
                continue
            if not title:
                title = text.splitlines()[0][:120]
            texts.append(text)
        page_section = (f"Slide {index}", title) if title else (f"Slide {index}",)
        for text in texts:
            kind = "heading" if text == title else "paragraph"
            blocks.append(
                Block(
                    kind=kind,
                    text=text,
                    char_start=offset,
                    char_end=offset + len(text),
                    page=index,
                    section_path=page_section,
                )
            )
            offset += len(text) + 2
        notes = ""
        try:
            if slide.has_notes_slide:
                notes = slide.notes_slide.notes_text_frame.text.strip()
        except Exception:
            notes = ""
        if notes:
            blocks.append(
                Block(
                    kind="paragraph",
                    text=notes,
                    char_start=offset,
                    char_end=offset + len(notes),
                    page=index,
                    section_path=page_section,
                    metadata={"notes": True},
                )
            )
            offset += len(notes) + 2
    return blocks


def extract_docx(path: Path, ctx: ExtractContext) -> ParsedDocument:
    blocks = _docx_blocks(path)
    text = "\n\n".join(b.text for b in blocks)
    return build_parsed(
        text=text,
        blocks=blocks,
        metadata={"format": "docx"},
        warnings=("no_text",) if not text.strip() else (),
        partial=not text.strip(),
    )


def extract_pptx(path: Path, ctx: ExtractContext) -> ParsedDocument:
    blocks = _pptx_blocks(path)
    text = "\n\n".join(b.text for b in blocks)
    return build_parsed(
        text=text,
        blocks=blocks,
        metadata={"format": "pptx"},
        warnings=("no_text",) if not text.strip() else (),
        partial=not text.strip(),
    )


__all__ = ["extract_docx", "extract_pptx", "table_to_markdown"]
