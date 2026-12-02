"""Extractor dispatch by file suffix."""

from __future__ import annotations

import logging
from pathlib import Path

from app.ingestion.extractors.base import ExtractContext, ParsedDocument
from app.ingestion.extractors.text import CODE_SUFFIXES

log = logging.getLogger("memoir.extract.registry")

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".rst", ".log"}
PDF_SUFFIXES = {".pdf"}
OFFICE_SUFFIXES = {".docx", ".pptx"}
TABLE_SUFFIXES = {".xlsx", ".csv", ".tsv"}
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff"}
AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".flac", ".ogg", ".opus", ".aac"}

SUPPORTED_SUFFIXES = (
    TEXT_SUFFIXES | PDF_SUFFIXES | OFFICE_SUFFIXES | TABLE_SUFFIXES | IMAGE_SUFFIXES | AUDIO_SUFFIXES | CODE_SUFFIXES
)

MIME_BY_SUFFIX = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".markdown": "text/markdown",
    ".rst": "text/x-rst",
    ".log": "text/plain",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".tsv": "text/tab-separated-values",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".bmp": "image/bmp",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".m4a": "audio/mp4",
    ".flac": "audio/flac",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".aac": "audio/aac",
}


def is_supported(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_SUFFIXES


def modality_for(path: Path) -> str:
    suffix = path.suffix.lower()
    if suffix in PDF_SUFFIXES:
        return "pdf"
    if suffix in OFFICE_SUFFIXES:
        return "office"
    if suffix in TABLE_SUFFIXES:
        return "table"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix in AUDIO_SUFFIXES:
        return "audio"
    if suffix in CODE_SUFFIXES:
        return "code"
    return "text"


def mime_for(path: Path) -> str:
    if path.suffix.lower() in CODE_SUFFIXES:
        return "text/plain"
    return MIME_BY_SUFFIX.get(path.suffix.lower(), "application/octet-stream")


async def extract(path: Path, ctx: ExtractContext) -> ParsedDocument:
    suffix = path.suffix.lower()
    try:
        if suffix in PDF_SUFFIXES:
            from app.ingestion.extractors.pdf import extract_pdf

            return extract_pdf(path, ctx)
        if suffix == ".docx":
            from app.ingestion.extractors.office import extract_docx

            return extract_docx(path, ctx)
        if suffix == ".pptx":
            from app.ingestion.extractors.office import extract_pptx

            return extract_pptx(path, ctx)
        if suffix == ".xlsx":
            from app.ingestion.extractors.table import extract_xlsx

            return extract_xlsx(path, ctx)
        if suffix in {".csv", ".tsv"}:
            from app.ingestion.extractors.table import extract_csv

            return extract_csv(path, ctx)
        if suffix in IMAGE_SUFFIXES:
            from app.ingestion.extractors.image import extract_image

            return await extract_image(path, ctx)
        if suffix in AUDIO_SUFFIXES:
            from app.ingestion.extractors.audio import extract_audio

            return await extract_audio(
                path, ctx, model_name=ctx.whisper_model, device=ctx.whisper_device
            )
        from app.ingestion.extractors.text import extract_text

        return extract_text(path, ctx)
    except Exception as exc:
        log.exception("extraction failed for %s", path)
        return ParsedDocument(
            text="",
            blocks=(),
            metadata={"format": suffix.lstrip("."), "error": str(exc)},
            warnings=(f"extraction_failed:{type(exc).__name__}", "no_text"),
            partial=True,
        )


__all__ = [
    "AUDIO_SUFFIXES",
    "IMAGE_SUFFIXES",
    "MIME_BY_SUFFIX",
    "OFFICE_SUFFIXES",
    "PDF_SUFFIXES",
    "SUPPORTED_SUFFIXES",
    "TABLE_SUFFIXES",
    "TEXT_SUFFIXES",
    "extract",
    "is_supported",
    "mime_for",
    "modality_for",
]
