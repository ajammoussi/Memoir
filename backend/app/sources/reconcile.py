"""Startup / full-scan reconciliation for a source.

The local walk compares (rel_path, size, mtime) against `documents`; files are only
marked missing after a complete, successful walk.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.domain.enums import JobKind, SourceKind
from app.ingestion.extractors.registry import is_supported, mime_for, modality_for
from app.settings import Settings, get_settings
from app.sources.paths import path_from_uri, uri_from_path

log = logging.getLogger("memoir.sources.reconcile")

LOCAL_SKIP_DIRS = {
    ".git", "node_modules", ".venv", "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build",
}


def walk_source(root: Path, *, recursive: bool) -> list[Path]:
    files: list[Path] = []
    if not root.exists():
        return files
    if recursive:
        for path in root.rglob("*"):
            if any(part in LOCAL_SKIP_DIRS for part in path.parts):
                continue
            if path.name.startswith(".") or path.name.startswith("~$"):
                continue
            if path.is_file() and is_supported(path):
                files.append(path)
    else:
        for path in root.iterdir():
            if path.is_file() and is_supported(path) and not path.name.startswith("."):
                files.append(path)
    return sorted(files)


async def reconcile_source(source_id: uuid.UUID, *, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        source = await repos.sources.get(source_id)
        if source is None:
            return {"skipped": True, "reason": "missing_source"}
        docs = await repos.documents.list_documents(limit=20_000, source_id=source_id)

    if source.kind != SourceKind.LOCAL:
        from app.sources.cloud.poller import poll_source

        return await poll_source(source_id, settings=settings)

    root = path_from_uri(source.uri)
    if not root.exists():
        async with SessionFactory() as session:
            async with session.begin():
                await Repos.from_session(session).sources.update(
                    source_id, last_error=f"root missing: {root}"
                )
        return {"error": f"root missing: {root}"}

    files = walk_source(root, recursive=source.recursive)
    by_uri = {doc.canonical_uri: doc for doc in docs if doc.deleted_at is None}
    enqueued = 0
    unchanged = 0
    for path in files:
        uri = uri_from_path(path)
        stat = path.stat()
        doc = by_uri.pop(uri, None)
        if doc is not None:
            same_size = doc.size_bytes == stat.st_size
            same_mtime = (
                doc.file_mtime is not None
                and abs(doc.file_mtime.timestamp() - stat.st_mtime) < 1.0
            )
            if same_size and same_mtime and doc.status in {"ready", "partial"}:
                unchanged += 1
                continue
        async with SessionFactory() as session:
            async with session.begin():
                repos = Repos.from_session(session)
                record = await repos.documents.ensure_document(
                    source_id=source_id,
                    canonical_uri=uri,
                    rel_path=path.resolve().relative_to(root.resolve()).as_posix(),
                    title=path.stem or path.name,
                    mime_type=mime_for(path),
                    modality=modality_for(path),
                    size_bytes=stat.st_size,
                    file_mtime=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                    raw_hash=None,
                    parser_version=settings.parser_version,
                    embedding_model=settings.embedding_model,
                    embedding_version=settings.embedding_version,
                )
                await repos.jobs.enqueue(
                    JobKind.INGEST_FILE,
                    {"doc_id": str(record.id)},
                    dedupe_key=f"ingest:{record.id}",
                )
        enqueued += 1

    deleted = 0
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            for _uri, doc in by_uri.items():
                await repos.jobs.enqueue(
                    JobKind.DELETE_DOC, {"doc_id": str(doc.id)}, dedupe_key=f"delete:{doc.id}"
                )
                deleted += 1
            await repos.sources.update(source_id, scanned=True, cursor={"files": len(files)})
    stats = {"enqueued": enqueued, "unchanged": unchanged, "deleted": deleted, "files": len(files)}
    log.info("reconciled source %s: %s", source_id, stats)
    return stats


__all__ = ["reconcile_source", "walk_source"]
