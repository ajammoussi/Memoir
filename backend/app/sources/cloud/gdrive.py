"""Public Google Drive folder access over REST (API key only, no OAuth)."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

from app.domain.errors import ProviderError
from app.domain.models import SourceRecord
from app.settings import Settings
from app.sources.cloud.base import CloudItem, ProviderTransientError, ScanResult
from app.sources.cloud.links import parse_google_drive

log = logging.getLogger("memoir.cloud.gdrive")

API = "https://www.googleapis.com/drive/v3"
FIELDS = (
    "nextPageToken, files(id, name, mimeType, size, modifiedTime, md5Checksum, webViewLink, parents)"
)
FOLDER_MIME = "application/vnd.google-apps.folder"
EXPORT_MAP = {
    "application/vnd.google-apps.document": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.spreadsheet": ("text/csv", ".csv"),
    "application/vnd.google-apps.presentation": ("application/pdf", ".pdf"),
    "application/vnd.google-apps.drawing": ("image/png", ".png"),
}


class GoogleDriveProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        if not settings.google_api_key:
            raise ProviderError("GOOGLE_API_KEY is not configured; Google Drive sources cannot sync")

    async def _get(self, client: httpx.AsyncClient, path: str, params: dict) -> dict:
        response = await client.get(f"{API}{path}", params={**params, "key": self.settings.google_api_key})
        if response.status_code in (429,) or response.status_code >= 500:
            raise ProviderTransientError(f"google drive transient {response.status_code}")
        if response.status_code in (403, 404):
            raise ProviderError(f"google drive {response.status_code}: {response.text[:200]}")
        response.raise_for_status()
        return response.json()

    async def scan(self, source: SourceRecord) -> ScanResult:
        parsed = parse_google_drive(source.uri)
        if parsed is None:
            return ScanResult(complete=False, error=f"unsupported Drive link: {source.uri}")
        root_id = parsed.resource_id
        items: list[CloudItem] = []
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                queue: list[tuple[str, str]] = [(root_id, "")]
                visited: set[str] = set()
                while queue:
                    folder_id, prefix = queue.pop(0)
                    if folder_id in visited:
                        continue
                    visited.add(folder_id)
                    token: str | None = None
                    while True:
                        params = {
                            "q": f"'{folder_id}' in parents and trashed=false",
                            "fields": FIELDS,
                            "pageSize": 1000,
                            "supportsAllDrives": "true",
                            "includeItemsFromAllDrives": "true",
                        }
                        if token:
                            params["pageToken"] = token
                        data = await self._get(client, "/files", params)
                        for entry in data.get("files", []):
                            name = entry.get("name") or entry["id"]
                            rel_path = f"{prefix}{name}"
                            mime = entry.get("mimeType", "")
                            if mime == FOLDER_MIME:
                                if source.recursive:
                                    queue.append((entry["id"], f"{rel_path}/"))
                                continue
                            export_mime, suffix = EXPORT_MAP.get(mime, (None, ""))
                            items.append(
                                CloudItem(
                                    provider_file_id=entry["id"],
                                    name=name,
                                    rel_path=rel_path + (suffix if not name.endswith(suffix) else ""),
                                    mime_type=export_mime or mime or "application/octet-stream",
                                    size=int(entry.get("size") or 0),
                                    modified=str(entry.get("modifiedTime") or ""),
                                    download_url=None,
                                    web_url=str(entry.get("webViewLink") or f"https://drive.google.com/file/d/{entry['id']}/view"),
                                    checksum=entry.get("md5Checksum"),
                                    export_mime=export_mime,
                                )
                            )
                        token = data.get("nextPageToken")
                        if not token:
                            break
        except ProviderTransientError as exc:
            log.warning("gdrive scan transient failure: %s", exc)
            return ScanResult(complete=False, error=str(exc))
        except ProviderError as exc:
            return ScanResult(complete=False, error=str(exc))
        except Exception as exc:
            log.warning("gdrive scan failed: %s", exc)
            return ScanResult(complete=False, error=str(exc))
        return ScanResult(items=tuple(items), complete=True)

    async def download(self, item: CloudItem, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            if item.export_mime:
                url = f"{API}/files/{item.provider_file_id}/export"
                params = {"mimeType": item.export_mime, "key": self.settings.google_api_key}
            else:
                url = f"{API}/files/{item.provider_file_id}"
                params = {"alt": "media", "key": self.settings.google_api_key}
            async with client.stream("GET", url, params=params) as response:
                if response.status_code in (429,) or response.status_code >= 500:
                    raise ProviderTransientError(f"download transient {response.status_code}")
                if response.status_code != 200:
                    raise ProviderError(f"download failed {response.status_code}")
                with dest.open("wb") as handle:
                    async for chunk in response.aiter_bytes():
                        handle.write(chunk)
        return dest


__all__ = ["GoogleDriveProvider"]
