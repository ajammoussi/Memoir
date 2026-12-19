"""Shareable-link parsing for Google Drive and OneDrive sources."""

from __future__ import annotations

import base64
import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

from app.domain.enums import SourceKind

_GDRIVE_FOLDER_RE = re.compile(r"/folders/([a-zA-Z0-9_-]+)")
_GDRIVE_FILE_RE = re.compile(r"/file/d/([a-zA-Z0-9_-]+)")


@dataclass(frozen=True)
class ParsedLink:
    kind: SourceKind
    resource_id: str
    is_folder: bool
    url: str


def parse_google_drive(url: str) -> ParsedLink | None:
    folder = _GDRIVE_FOLDER_RE.search(url)
    if folder:
        return ParsedLink(SourceKind.GDRIVE, folder.group(1), True, url)
    file_match = _GDRIVE_FILE_RE.search(url)
    if file_match:
        return ParsedLink(SourceKind.GDRIVE, file_match.group(1), False, url)
    query = parse_qs(urlparse(url).query)
    if "id" in query:
        return ParsedLink(SourceKind.GDRIVE, query["id"][0], True, url)
    return None


def parse_onedrive(url: str) -> ParsedLink | None:
    if "1drv.ms" in url or "onedrive.live.com" in url or "sharepoint.com" in url:
        return ParsedLink(SourceKind.ONEDRIVE, url, True, url)
    return None


def parse_link(url: str) -> ParsedLink | None:
    return parse_google_drive(url) or parse_onedrive(url)


def encode_sharing_token(share_url: str) -> str:
    encoded = base64.urlsafe_b64encode(share_url.encode("utf-8")).decode("ascii").rstrip("=")
    return f"u!{encoded}"


__all__ = [
    "ParsedLink",
    "encode_sharing_token",
    "parse_google_drive",
    "parse_link",
    "parse_onedrive",
]
