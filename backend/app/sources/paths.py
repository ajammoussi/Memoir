"""File URI helpers and allowed-root validation."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import unquote, urlparse

from app.domain.errors import PathNotAllowed

FILE_PREFIX = "file:///"


def uri_from_path(path: Path) -> str:
    resolved = Path(path).expanduser().resolve()
    return resolved.as_uri()


def path_from_uri(uri: str) -> Path:
    if not uri.startswith("file://"):
        raise PathNotAllowed(f"not a local file URI: {uri}")
    parsed = urlparse(uri)
    if parsed.netloc in {"", "localhost"}:
        raw = unquote(parsed.path)
    elif len(parsed.netloc) == 2 and parsed.netloc[1] == ":":
        # Windows drive in the authority: file://C:/path
        raw = unquote(parsed.netloc + parsed.path)
    else:
        raise PathNotAllowed(f"unsupported file URI host: {uri}")
    if len(raw) >= 3 and raw[0] == "/" and raw[1].isalpha() and raw[2] == ":":
        # Windows drive in the URL path: file:///C:/path
        raw = raw[1:]
    if not raw:
        raise PathNotAllowed(f"not a local file URI: {uri}")
    return Path(raw)


def is_local_uri(uri: str) -> bool:
    return uri.startswith("file://")


def normalize_path(raw: str | Path) -> Path:
    return Path(str(raw)).expanduser().resolve()


def resolve_under_allowed_root(raw: str | Path, roots: list[Path] | tuple[Path, ...]) -> Path:
    path = normalize_path(raw)
    for root in roots:
        try:
            path.relative_to(Path(root).expanduser().resolve())
            return path
        except ValueError:
            continue
    raise PathNotAllowed(
        f"path {path} is outside the allowed roots: {', '.join(str(r) for r in roots) or '(none configured)'}"
    )


def display_name_for(path: Path) -> str:
    return path.name or path.as_posix()


__all__ = [
    "FILE_PREFIX",
    "display_name_for",
    "is_local_uri",
    "normalize_path",
    "path_from_uri",
    "resolve_under_allowed_root",
    "uri_from_path",
]
