"""Image extraction: EXIF allowlist, OCR text, VLM caption."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from app.ingestion.extractors.base import Block, ExtractContext, ParsedDocument, build_parsed

log = logging.getLogger("memoir.extract.image")

EXIF_ALLOWLIST = ("DateTimeOriginal", "Make", "Model", "Orientation")

_ocr_engine = None


def _get_ocr():
    global _ocr_engine
    if _ocr_engine is None:
        from rapidocr_onnxruntime import RapidOCR

        _ocr_engine = RapidOCR()
    return _ocr_engine


def _read_exif(path: Path) -> dict:
    try:
        from PIL import Image
        from PIL.ExifTags import TAGS

        with Image.open(path) as image:
            exif = image.getexif()
            out = {}
            for tag_id, value in exif.items():
                tag = TAGS.get(tag_id, str(tag_id))
                if tag in EXIF_ALLOWLIST:
                    out[tag] = str(value)
            return out
    except Exception:
        return {}


def _run_ocr(path: Path) -> tuple[str, int]:
    try:
        engine = _get_ocr()
        result, _ = engine(str(path))
    except Exception as exc:
        log.warning("OCR failed for %s: %s", path.name, exc)
        return "", 0
    lines = [item[1].strip() for item in (result or []) if item and item[1] and item[1].strip()]
    return "\n".join(lines), len(lines)


async def extract_image(path: Path, ctx: ExtractContext) -> ParsedDocument:
    metadata: dict = {"format": path.suffix.lower().lstrip(".")}
    warnings: list[str] = []
    metadata.update({f"exif_{k}": v for k, v in _read_exif(path).items()})

    ocr_text, line_count = ("", 0)
    if ctx.ocr_enabled:
        ocr_text, line_count = await asyncio.to_thread(_run_ocr, path)
    else:
        warnings.append("ocr_disabled")

    caption = None
    if ctx.vlm_enabled and ctx.caption is not None:
        try:
            caption = await ctx.caption(path.read_bytes(), path.suffix.lower())
        except Exception as exc:
            log.warning("caption failed for %s: %s", path.name, exc)
            caption = None
    elif not ctx.vlm_enabled:
        warnings.append("vlm_disabled")

    parts: list[str] = []
    if caption:
        parts.append(caption.strip())
    if ocr_text:
        parts.append(ocr_text)
    text = "\n\n".join(part for part in parts if part).strip()
    if not text:
        return ParsedDocument(
            text="",
            blocks=(),
            metadata=metadata,
            warnings=tuple(sorted(set(warnings) | {"no_text"})),
            partial=True,
        )
    blocks: list[Block] = []
    offset = 0
    if caption:
        blocks.append(
            Block(
                kind="caption",
                text=caption.strip(),
                char_start=0,
                char_end=len(caption.strip()),
                metadata={"extractor": "vlm"},
            )
        )
        offset = len(caption.strip()) + 2
    if ocr_text:
        blocks.append(
            Block(
                kind="paragraph",
                text=ocr_text,
                char_start=offset,
                char_end=offset + len(ocr_text),
                metadata={"extractor": "ocr", "lines": line_count},
            )
        )
    return build_parsed(text=text, blocks=blocks, metadata=metadata, warnings=warnings)


__all__ = ["EXIF_ALLOWLIST", "extract_image"]
