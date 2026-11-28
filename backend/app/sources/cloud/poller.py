"""Cloud polling: scan, download, enqueue. Deletion only after a complete scan."""

from __future__ import annotations

import asyncio
import hashlib
import logging
import uuid
from datetime import datetime
from pathlib import Path

from app.db.base import SessionFactory
from app.db.repositories import Repos
from app.domain.enums import JobKind, SourceKind
from app.domain.errors import ProviderError
from app.domain.models import SourceRecord
from app.ingestion.extractors.registry import mime_for, modality_for
from app.settings import Settings, get_settings
from app.sources.cloud.base import CloudItem, CloudProvider, ProviderTransientError
from app.sources.cloud.gdrive import GoogleDriveProvider
from app.sources.cloud.onedrive import OneDriveProvider

log = logging.getLogger("memoir.cloud.poller")


def provider_for(source: SourceRecord, settings: Settings) -> CloudProvider:
    if source.kind == SourceKind.GDRIVE:
        return GoogleDriveProvider(settings)
    if source.kind == SourceKind.ONEDRIVE:
        return OneDriveProvider(settings)
    raise ProviderError(f"source {source.id} is not a cloud source")


def signature(item: CloudItem) -> list:
    return [item.modified or "", item.size or 0, item.checksum or ""]


def is_unchanged(state: dict, item: CloudItem) -> bool:
    return state.get(item.provider_file_id) == signature(item)


def download_path(settings: Settings, digest: str, suffix: str) -> Path:
    return settings.cache_dir / digest[:2] / f"{digest}{suffix or ''}"


def _parse_iso(raw: str) -> datetime | None:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None


def _modality(mime: str, name: str) -> str:
    if mime.startswith("image/"):
        return "image"
    if mime.startswith("audio/"):
        return "audio"
    if mime == "application/pdf":
        return "pdf"
    return modality_for(Path(name))


async def poll_source(source_id: uuid.UUID, *, settings: Settings | None = None) -> dict:
    settings = settings or get_settings()
    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        source = await repos.sources.get(source_id)
        if source is None:
            return {"skipped": True, "reason": "missing_source"}
        if not source.enabled:
            return {"skipped": True, "reason": "disabled"}
        docs = await repos.documents.list_documents(limit=10_000, source_id=source_id)

    try:
        provider = provider_for(source, settings)
    except ProviderError as exc:
        async with SessionFactory() as session:
            async with session.begin():
                await Repos.from_session(session).sources.update(source_id, last_error=str(exc))
        return {"error": str(exc), "complete": False}

    result = await provider.scan(source)
    if not result.complete:
        async with SessionFactory() as session:
            async with session.begin():
                await Repos.from_session(session).sources.update(
                    source_id, last_error=result.error or "scan incomplete"
                )
        log.warning("scan incomplete for %s: %s", source_id, result.error)
        return {"complete": False, "error": result.error, "enqueued": 0, "deleted": 0}

    state: dict = dict(source.cursor.get("items", {})) if source.cursor else {}
    known = {doc.provider_file_id: doc for doc in docs if doc.provider_file_id}
    enqueued = 0
    unchanged = 0
    for item in result.items:
        if is_unchanged(state, item) and item.provider_file_id in known:
            unchanged += 1
            continue
        suffix = Path(item.rel_path).suffix.lower()
        digest = hashlib.sha256(
            f"{source_id}:{item.provider_file_id}:{item.modified}:{item.size}:{item.checksum}".encode()
        ).hexdigest()
        dest = download_path(settings, digest, suffix)
        try:
            if not dest.exists():
                await provider.download(item, dest)
        except (ProviderTransientError, ProviderError) as exc:
            log.warning("download failed for %s: %s", item.rel_path, exc)
            continue
        async with SessionFactory() as session:
            async with session.begin():
                repos = Repos.from_session(session)
                doc = await repos.documents.ensure_document(
                    source_id=source_id,
                    canonical_uri=item.web_url or f"{source.uri}#{item.provider_file_id}",
                    provider_file_id=item.provider_file_id,
                    rel_path=item.rel_path,
                    title=Path(item.rel_path).stem or item.name,
                    mime_type=item.mime_type or mime_for(Path(item.rel_path)),
                    modality=_modality(item.mime_type or "", item.name),
                    size_bytes=item.size or None,
                    file_mtime=_parse_iso(item.modified),
                    raw_hash=None,
                    parser_version=settings.parser_version,
                    embedding_model=settings.embedding_model,
                    embedding_version=settings.embedding_version,
                )
                await repos.jobs.enqueue(
                    JobKind.INGEST_FILE,
                    {"doc_id": str(doc.id), "local_path": str(dest)},
                    dedupe_key=f"ingest:{doc.id}",
                )
        state[item.provider_file_id] = signature(item)
        enqueued += 1

    seen = {item.provider_file_id for item in result.items}
    deleted = 0
    async with SessionFactory() as session:
        async with session.begin():
            repos = Repos.from_session(session)
            for provider_id, doc in known.items():
                if provider_id in seen or doc.deleted_at is not None:
                    continue
                await repos.jobs.enqueue(
                    JobKind.DELETE_DOC, {"doc_id": str(doc.id)}, dedupe_key=f"delete:{doc.id}"
                )
                deleted += 1
            for provider_id in list(state):
                if provider_id not in seen:
                    state.pop(provider_id, None)
            await repos.sources.update(
                source_id, scanned=True, cursor={"items": state, "count": len(seen)}
            )
    return {
        "complete": True,
        "enqueued": enqueued,
        "unchanged": unchanged,
        "deleted": deleted,
        "items": len(result.items),
    }


async def poll_loop(source_id: uuid.UUID, stop: asyncio.Event, *, settings: Settings | None = None) -> None:
    settings = settings or get_settings()
    while not stop.is_set():
        try:
            await poll_source(source_id, settings=settings)
        except Exception:
            log.exception("poll failed for %s", source_id)
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.cloud_poll_seconds)
        except TimeoutError:
            continue


__all__ = ["download_path", "is_unchanged", "poll_loop", "poll_source", "provider_for", "signature"]
