"""Public OneDrive/SharePoint access over Microsoft Graph (no auth)."""

from __future__ import annotations

import logging
from pathlib import Path

import httpx

from app.domain.errors import ProviderError
from app.domain.models import SourceRecord
from app.settings import Settings
from app.sources.cloud.base import CloudItem, ProviderTransientError, ScanResult
from app.sources.cloud.links import encode_sharing_token

log = logging.getLogger("memoir.cloud.onedrive")

GRAPH = "https://graph.microsoft.com/v1.0"
SELECT = "id,name,size,lastModifiedDateTime,webUrl,file,folder,@microsoft.graph.downloadUrl"


class OneDriveProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def _get(self, client: httpx.AsyncClient, url: str) -> dict:
        response = await client.get(url)
        if response.status_code == 429 or response.status_code >= 500:
            raise ProviderTransientError(f"graph transient {response.status_code}")
        if response.status_code in (401, 403, 404, 410):
            raise ProviderError(f"graph {response.status_code}: {response.text[:200]}")
        response.raise_for_status()
        return response.json()

    def _item_to_cloud(self, item: dict, prefix: str) -> CloudItem:
        name = item.get("name") or item["id"]
        file_info = item.get("file") or {}
        hashes = file_info.get("hashes") or {}
        checksum = hashes.get("quickXorHash") or hashes.get("sha1Hash") or hashes.get("sha256Hash")
        mime = file_info.get("mimeType") or "application/octet-stream"
        return CloudItem(
            provider_file_id=item["id"],
            name=name,
            rel_path=f"{prefix}{name}",
            mime_type=mime,
            size=int(item.get("size") or 0),
            modified=str(item.get("lastModifiedDateTime") or ""),
            download_url=item.get("@microsoft.graph.downloadUrl"),
            web_url=str(item.get("webUrl") or ""),
            checksum=checksum,
        )

    async def scan(self, source: SourceRecord) -> ScanResult:
        token = encode_sharing_token(source.uri)
        items: list[CloudItem] = []
        try:
            async with httpx.AsyncClient(timeout=30.0) as client:
                root = await self._get(
                    client, f"{GRAPH}/shares/{token}/driveItem?$select={SELECT}"
                )
                if "folder" not in root:
                    items.append(self._item_to_cloud(root, ""))
                    return ScanResult(items=tuple(items), complete=True)
                queue: list[tuple[str | None, str]] = [(None, "")]
                visited: set[str] = set()
                while queue:
                    item_id, prefix = queue.pop(0)
                    if item_id is not None:
                        if item_id in visited:
                            continue
                        visited.add(item_id)
                    if item_id is None:
                        url = f"{GRAPH}/shares/{token}/driveItem/children?$select={SELECT}&$top=999"
                    else:
                        url = f"{GRAPH}/shares/{token}/items/{item_id}/children?$select={SELECT}&$top=999"
                    while url:
                        data = await self._get(client, url)
                        for child in data.get("value", []):
                            name = child.get("name") or ""
                            if "folder" in child:
                                if source.recursive:
                                    queue.append((child["id"], f"{prefix}{name}/"))
                                continue
                            if "file" not in child:
                                continue
                            items.append(self._item_to_cloud(child, prefix))
                        url = data.get("@odata.nextLink")
        except ProviderTransientError as exc:
            log.warning("onedrive scan transient failure: %s", exc)
            return ScanResult(complete=False, error=str(exc))
        except ProviderError as exc:
            return ScanResult(complete=False, error=str(exc))
        except Exception as exc:
            log.warning("onedrive scan failed: %s", exc)
            return ScanResult(complete=False, error=str(exc))
        return ScanResult(items=tuple(items), complete=True)

    async def download(self, item: CloudItem, dest: Path) -> Path:
        if not item.download_url:
            raise ProviderError(f"no download URL for {item.name}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client:
            async with client.stream("GET", item.download_url) as response:
                if response.status_code == 429 or response.status_code >= 500:
                    raise ProviderTransientError(f"download transient {response.status_code}")
                if response.status_code != 200:
                    raise ProviderError(f"download failed {response.status_code}")
                with dest.open("wb") as handle:
                    async for chunk in response.aiter_bytes():
                        handle.write(chunk)
        return dest


__all__ = ["OneDriveProvider"]
