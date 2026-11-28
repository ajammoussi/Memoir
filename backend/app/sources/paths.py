"""File URI helpers and allowed-root validation."""

from __future__ import annotations

from pathlib import Path

from app.domain.errors import PathNotAllowed

FILE_PREFIX = "file:///"


def uri_from_path(path: Path) -> str:
    resolved = path.expanduser().resolve()
    return FILE_PREFIX + resolved.as_posix().lstrip("/")


def path_from_uri(uri: str) -> Path:
    if uri.startswith(FILE_PREFIX):
        raw = uri[len(FILE_PREFIX) :]
    elif uri.startswith("file://"):
        raw = uri[len("file://") :]
    else:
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
