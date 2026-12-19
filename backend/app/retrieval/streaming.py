"""Callbacks used by the retrieval workflow to stream an answer over SSE."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class StreamHooks:
    on_token: Callable[[str], Awaitable[None]] | None = None
    on_stage: Callable[[str], Awaitable[None]] | None = None
    on_reset: Callable[[], Awaitable[None]] | None = None


__all__ = ["StreamHooks"]
