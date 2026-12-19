"""Cloud provider contract. One scan result type, explicit completeness."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.domain.models import SourceRecord


@dataclass(frozen=True)
class CloudItem:
    provider_file_id: str
    name: str
    rel_path: str
    mime_type: str
    size: int
    modified: str
    download_url: str | None
    web_url: str
    checksum: str | None = None
    export_mime: str | None = None


@dataclass(frozen=True)
class ScanResult:
    items: tuple[CloudItem, ...] = ()
    complete: bool = True
    error: str | None = None


class CloudProvider(Protocol):
    async def scan(self, source: SourceRecord) -> ScanResult: ...

    async def download(self, item: CloudItem, dest: Path) -> Path: ...


class ProviderTransientError(Exception):
    """Raised for 429/5xx/timeouts: callers must not delete anything."""


__all__ = ["CloudItem", "CloudProvider", "ProviderTransientError", "ScanResult"]
