"""Ingest one file for debugging: creates the local source if needed, then runs the pipeline.

    python scripts/ingest.py path/to/file.pdf [--force]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db.base import SessionFactory, dispose_engine
from app.db.repositories import Repos
from app.domain.enums import SourceKind
from app.ingestion.extractors.registry import is_supported, mime_for, modality_for
from app.ingestion.pipeline import IngestionPipeline
from app.settings import get_settings
from app.sources.paths import uri_from_path


async def ingest(path: Path, *, force: bool = False, ready=None) -> dict:
    settings = get_settings()
    path = path.expanduser().resolve()
    if not path.is_file():
        raise SystemExit(f"not a file: {path}")
    if not is_supported(path):
        raise SystemExit(f"unsupported extension: {path.suffix}")
    root = path.parent
    stat = path.stat()
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            source = await repos.sources.create(
                kind=SourceKind.LOCAL,
                uri=uri_from_path(root),
                display_name=root.name,
                recursive=False,
            )
            doc = await repos.documents.ensure_document(
                source_id=source.id,
                canonical_uri=uri_from_path(path),
                rel_path=path.name,
                title=path.stem,
                mime_type=mime_for(path),
                modality=modality_for(path),
                size_bytes=stat.st_size,
                file_mtime=None,
                raw_hash=None,
                parser_version=settings.parser_version,
                embedding_model=settings.embedding_model,
                embedding_version=settings.embedding_version,
            )
    pipeline = IngestionPipeline(settings=settings, on_ready=ready)
    result = await pipeline.ingest_document(doc.id, force=force)
    return {
        "doc_id": str(result.doc_id),
        "status": result.status,
        "version": result.version,
        "chunks": result.chunk_count,
        "points": result.point_count,
        "unchanged": result.unchanged,
        "warnings": result.warnings,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("path", type=Path)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    try:
        print(json.dumps(asyncio.run(ingest(args.path, force=args.force)), indent=2))
    finally:
        asyncio.run(dispose_engine())


if __name__ == "__main__":
    main()
