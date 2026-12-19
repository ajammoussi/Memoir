"""Audio transcription with faster-whisper (VAD, timestamped segments)."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from app.ingestion.extractors.base import Block, ExtractContext, ParsedDocument, build_parsed

log = logging.getLogger("memoir.extract.audio")

_MODELS: dict[tuple[str, str], object] = {}


def _get_model(model_name: str, device: str):
    key = (model_name, device)
    if key not in _MODELS:
        from faster_whisper import WhisperModel

        compute_type = "int8" if device == "cpu" else "float16"
        _MODELS[key] = WhisperModel(model_name, device=device, compute_type=compute_type)
    return _MODELS[key]


def _transcribe(path: Path, model_name: str, device: str) -> tuple[list[tuple[float, float, str]], str]:
    model = _get_model(model_name, device)
    segments, info = model.transcribe(str(path), vad_filter=True, beam_size=1)
    out: list[tuple[float, float, str]] = []
    for segment in segments:
        text = (segment.text or "").strip()
        if text:
            out.append((float(segment.start), float(segment.end), text))
    return out, getattr(info, "language", "") or ""


async def extract_audio(path: Path, ctx: ExtractContext, *, model_name: str = "base.en", device: str = "cpu") -> ParsedDocument:
    try:
        segments, language = await asyncio.to_thread(_transcribe, path, model_name, device)
    except Exception as exc:
        log.warning("transcription failed for %s: %s", path.name, exc)
        return ParsedDocument(
            text="",
            blocks=(),
            metadata={"format": path.suffix.lower().lstrip(".")},
            warnings=("transcription_failed", "no_text"),
            partial=True,
        )
    blocks: list[Block] = []
    offset = 0
    for start, end, text in segments:
        blocks.append(
            Block(
                kind="transcript",
                text=text,
                char_start=offset,
                char_end=offset + len(text),
                section_path=(f"[{int(start // 60):02d}:{int(start % 60):02d}]",),
                metadata={"start": start, "end": end},
            )
        )
        offset += len(text) + 2
    text = "\n".join(block.text for block in blocks)
    return build_parsed(
        text=text,
        blocks=blocks,
        metadata={
            "format": path.suffix.lower().lstrip("."),
            "language": language,
            "segments": len(blocks),
        },
        warnings=("no_text",) if not text.strip() else (),
        partial=not text.strip(),
    )


__all__ = ["extract_audio"]
