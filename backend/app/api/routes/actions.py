"""Action-item listing."""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Query

from app.api import mappers
from app.api.deps import ReposDep
from app.api.schemas import ActionView

router = APIRouter(tags=["actions"])


@router.get("/actions", response_model=dict)
async def list_actions(
    repos: ReposDep,
    status: str | None = Query(default="open"),
    due_before: date | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=1000),
) -> dict:
    actions = await repos.actions.list(status=status, due_before=due_before, limit=limit)
    items: list[ActionView] = [mappers.action_view(action) for action in actions]
    return {"items": items}


__all__ = ["router"]
