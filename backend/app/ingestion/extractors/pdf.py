"""PDF extraction with page provenance and OCR fallback for scans."""

from __future__ import annotations

import logging
from pathlib import Path

from app.ingestion.extractors.base import (
    Block,
    ExtractContext,
    ParsedDocument,
    build_parsed,
    markdown_blocks,
)

log = logging.getLogger("memoir.extract.pdf")


def _from_pymupdf4llm(path: Path) -> tuple[str, list[Block], list[str]]:
    import pymupdf4llm

    pages = pymupdf4llm.to_markdown(str(path), page_chunks=True)
    text_parts: list[str] = []
    blocks: list[Block] = []
    offset = 0
    warnings: list[str] = []
    for entry in pages:
        page_no = int(entry.get("metadata", {}).get("page", len(text_parts)) or 0) + 1
        page_text = (entry.get("text") or "").strip()
        if not page_text:
            continue
        page_blocks = markdown_blocks(page_text)
        if not page_blocks:
            page_blocks = [
                Block(
                    kind="paragraph",
                    text=page_text,
                    char_start=0,
                    char_end=len(page_text),
                    page=page_no,
                )
            ]
        for block in page_blocks:
            blocks.append(
                Block(
                    kind=block.kind,
                    text=block.text,
                    char_start=offset + block.char_start,
                    char_end=offset + block.char_end,
                    page=page_no,
                    section_path=block.section_path,
                )
            )
        text_parts.append(page_text)
        offset += len(page_text) + 2
    if not text_parts:
        warnings.append("pymupdf4llm_empty")
    return "\n\n".join(text_parts), blocks, warnings


def _from_fitz(path: Path) -> tuple[str, list[Block], list[str]]:
    import pymupdf

    doc = pymupdf.open(str(path))
    parts: list[str] = []
    blocks: list[Block] = []
    offset = 0
    for index, page in enumerate(doc, start=1):
        page_text = page.get_text("text").strip()
        if not page_text:
            continue
        parts.append(page_text)
        blocks.append(
            Block(
                kind="paragraph",
                text=page_text,
                char_start=offset,
                char_end=offset + len(page_text),
                page=index,
            )
        )
        offset += len(page_text) + 2
    doc.close()
    return "\n\n".join(parts), blocks, []


def _ocr_pages(path: Path, *, max_pages: int = 20) -> tuple[str, list[Block]]:
    import pymupdf
    from rapidocr_onnxruntime import RapidOCR

    engine = RapidOCR()
    doc = pymupdf.open(str(path))
    texts: list[str] = []
    blocks: list[Block] = []
    offset = 0
    for index, page in enumerate(doc, start=1):
        if index > max_pages:
            break
        pixmap = page.get_pixmap(dpi=200)
        result, _ = engine(pixmap.tobytes("png"))
        lines = [item[1] for item in (result or []) if item and item[1]]
        page_text = "\n".join(lines).strip()
        if not page_text:
            continue
        texts.append(page_text)
        blocks.append(
            Block(
                kind="paragraph",
                text=page_text,
                char_start=offset,
                char_end=offset + len(page_text),
                page=index,
                metadata={"extractor": "ocr"},
            )
        )
        offset += len(page_text) + 2
    doc.close()
    return "\n\n".join(texts), blocks


def extract_pdf(path: Path, ctx: ExtractContext) -> ParsedDocument:
    warnings: list[str] = []
    partial = False
    text, blocks, extractor = "", [], "pymupdf4llm"
    try:
        text, blocks, pdf_warnings = _from_pymupdf4llm(path)
        warnings.extend(pdf_warnings)
    except Exception as exc:
        log.warning("pymupdf4llm failed for %s: %s", path.name, exc)
        warnings.append("pymupdf4llm_failed")
    if len(text.strip()) < 40:
        try:
            text, blocks = _from_fitz(path)
            extractor = "pymupdf"
        except Exception as exc:
            log.warning("pymupdf failed for %s: %s", path.name, exc)
            warnings.append("pymupdf_failed")
    if len(text.strip()) < 40 and ctx.ocr_enabled:
        try:
            text, blocks = _ocr_pages(path)
            extractor = "ocr"
            if text.strip():
                warnings.append("ocr_used")
        except Exception as exc:
            log.warning("pdf OCR failed for %s: %s", path.name, exc)
            warnings.append("ocr_failed")
    if len(text) > ctx.max_chars:
        text = text[: ctx.max_chars]
        blocks = [b for b in blocks if b.char_start < ctx.max_chars]
        warnings.append("truncated")
        partial = True
    if not text.strip():
        return ParsedDocument(
            text="",
            blocks=(),
            metadata={"format": "pdf", "extractor": extractor},
            warnings=tuple(sorted(set(warnings) | {"no_text"})),
            partial=True,
        )
    return build_parsed(
        text=text,
        blocks=blocks,
        metadata={"format": "pdf", "extractor": extractor},
        warnings=warnings,
        partial=partial,
    )


__all__ = ["extract_pdf"]
