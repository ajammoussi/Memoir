"""Local source watching: watchfiles debounce, move detection, enqueue jobs."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from datetime import UTC, datetime
from pathlib import Path

from watchfiles import Change, awatch
from watchfiles.filters import DefaultFilter

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.domain.enums import JobKind
from app.domain.models import SourceRecord
from app.ingestion.extractors.registry import is_supported, mime_for, modality_for
from app.settings import Settings, get_settings
from app.sources.paths import path_from_uri, uri_from_path

log = logging.getLogger("memoir.sources.local")

IGNORE_DIRS = (
    ".git",
    "node_modules",
    ".venv",
    "__pycache__",
    ".mypy_cache",
    ".pytest_cache",
    "dist",
    "build",
    ".cache",
)
IGNORE_SUFFIXES = (".tmp", ".part", ".crdownload", ".swp", ".lock", ".pyc")


def _root_for(source: SourceRecord) -> Path:
    return path_from_uri(source.uri)


class WorkspaceFilter(DefaultFilter):
    def __init__(self, source: SourceRecord) -> None:
        super().__init__(
            ignore_dirs=list(IGNORE_DIRS),
            ignore_entity_patterns=[
                r"^desktop\.ini$",
                r"^Thumbs\.db$",
                r"^\.DS_Store$",
                r"^~\$.*",
                r".*\.(tmp|part|swp|lock|pyc)$",
            ],
        )
        self.source = source

    def __call__(self, change: Change, path: str) -> bool:
        if not super().__call__(change, path):
            return False
        candidate = Path(path)
        if candidate.name.startswith(".") or candidate.name.startswith("~$"):
            return False
        if candidate.suffix.lower() in IGNORE_SUFFIXES:
            return False
        if self.source.include_globs and not any(
            candidate.match(pat) for pat in self.source.include_globs
        ):
            return False
        if self.source.exclude_globs and any(
            candidate.match(pat) for pat in self.source.exclude_globs
        ):
            return False
        if candidate.is_dir():
            return True
        try:
            candidate.resolve().relative_to(_root_for(self.source))
        except ValueError:
            return False
        return is_supported(candidate)


def _raw_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


async def _wait_stable(path: Path, *, attempts: int = 3, delay: float = 0.3) -> bool:
    previous = None
    for _ in range(attempts):
        try:
            stat = path.stat()
        except FileNotFoundError:
            return False
        current = (stat.st_size, stat.st_mtime_ns)
        if previous == current:
            return True
        previous = current
        await asyncio.sleep(delay)
    return True


async def _find_doc(source_id: uuid.UUID, uri: str):
    async with SessionFactory() as session:
        return await Repos.from_session(session).documents.get_by_uri(source_id, uri)


async def enqueue_ingest(
    source: SourceRecord, path: Path, settings: Settings
) -> uuid.UUID | None:
    stat = path.stat()
    uri = uri_from_path(path)
    raw_hash = await asyncio.to_thread(_raw_hash, path)
    rel_path = path.resolve().relative_to(_root_for(source)).as_posix()
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            doc = await repos.documents.ensure_document(
                source_id=source.id,
                canonical_uri=uri,
                rel_path=rel_path,
                title=path.stem or path.name,
                mime_type=mime_for(path),
                modality=modality_for(path),
                size_bytes=stat.st_size,
                file_mtime=datetime.fromtimestamp(stat.st_mtime, tz=UTC),
                raw_hash=raw_hash,
                parser_version=settings.parser_version,
                embedding_model=settings.embedding_model,
                embedding_version=settings.embedding_version,
            )
            await repos.jobs.enqueue(
                JobKind.INGEST_FILE, {"doc_id": str(doc.id)}, dedupe_key=f"ingest:{doc.id}"
            )
            return doc.id


async def enqueue_delete(source: SourceRecord, uri: str) -> uuid.UUID | None:
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            doc = await repos.documents.get_by_uri(source.id, uri)
            if doc is None:
                return None
            await repos.jobs.enqueue(
                JobKind.DELETE_DOC, {"doc_id": str(doc.id)}, dedupe_key=f"delete:{doc.id}"
            )
            return doc.id


async def _promote_move(source: SourceRecord, old_uri: str, path: Path) -> bool:
    rel_path = path.resolve().relative_to(_root_for(source)).as_posix()
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            doc = await repos.documents.get_by_uri(source.id, old_uri)
            if doc is None:
                return False
            await repos.documents.update_canonical_uri(
                doc.id, canonical_uri=uri_from_path(path), rel_path=rel_path
            )
            await repos.jobs.enqueue(
                JobKind.REBUILD_EDGES,
                {"doc_id": str(doc.id)},
                dedupe_key=f"edges:{doc.id}",
                priority=-1,
            )
            return True


async def reconcile_batch(
    source: SourceRecord, changes: set[tuple[Change, str]], settings: Settings
) -> dict:
    deleted: dict[str, Path] = {}
    touched: dict[str, Path] = {}
    for change, raw_path in changes:
        path = Path(raw_path)
        if path.is_dir() or path.suffix.lower() in IGNORE_SUFFIXES:
            continue
        if change == Change.deleted:
            deleted[uri_from_path(path)] = path
        else:
            touched[uri_from_path(path)] = path

    stats = {"ingested": 0, "deleted": 0, "moved": 0, "skipped": 0}
    deleted_hashes: dict[str, str] = {}
    for uri in list(deleted):
        doc = await _find_doc(source.id, uri)
        if doc is None:
            deleted.pop(uri)
            continue
        deleted_hashes[uri] = doc.raw_hash or ""

    pending: dict[str, Path] = {}
    for uri, path in touched.items():
        if not await _wait_stable(path):
            stats["skipped"] += 1
            continue
        digest = await asyncio.to_thread(_raw_hash, path)
        moved = False
        for old_uri, old_hash in list(deleted_hashes.items()):
            if old_hash and old_hash == digest:
                if await _promote_move(source, old_uri, path):
                    deleted.pop(old_uri, None)
                    deleted_hashes.pop(old_uri, None)
                    stats["moved"] += 1
                moved = True
                break
        if not moved:
            pending[uri] = path

    for uri in deleted:
        if await enqueue_delete(source, uri):
            stats["deleted"] += 1
    for path in pending.values():
        if await enqueue_ingest(source, path, settings):
            stats["ingested"] += 1
    return stats


async def watch_source(source: SourceRecord, stop: asyncio.Event, *, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    root = _root_for(source)
    if not root.exists():
        log.warning("watch root missing for source %s: %s", source.id, root)
        return
    log.info("watching %s (recursive=%s)", root, source.recursive)
    async for changes in awatch(
        root,
        recursive=source.recursive,
        watch_filter=WorkspaceFilter(source),
        debounce=1500,
        step=100,
        stop_event=stop,
    ):
        try:
            stats = await reconcile_batch(source, changes, settings=settings)
            log.info("watch batch %s", stats)
        except Exception:
            log.exception("watch batch failed for %s", source.id)


__all__ = ["WorkspaceFilter", "enqueue_delete", "enqueue_ingest", "reconcile_batch", "watch_source"]
