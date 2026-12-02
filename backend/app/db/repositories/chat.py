"""Chat session and message persistence (citations survive restarts)."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ChatMessage, ChatSession
from app.domain.models import ChatMessageRecord


class ChatRepo:
    def __init__(self, session: AsyncSession) -> None:
        self.s = session

    async def ensure_session(self, session_key: str, *, title: str | None = None) -> uuid.UUID:
        stmt = (
            pg_insert(ChatSession)
            .values(id=uuid.uuid4(), session_key=session_key, title=title)
            .on_conflict_do_update(
                index_elements=["session_key"],
                set_={"updated_at": func.now()},
            )
            .returning(ChatSession.id)
        )
        return (await self.s.execute(stmt)).scalar_one()

    async def session_id(self, session_key: str) -> uuid.UUID | None:
        return (
            await self.s.execute(select(ChatSession.id).where(ChatSession.session_key == session_key))
        ).scalar_one_or_none()

    async def add_message(
        self,
        *,
        session_key: str,
        role: str,
        content: str,
        citations: Sequence[dict] = (),
        related: Sequence[dict] = (),
        graph: dict | None = None,
        confidence: dict | None = None,
        warnings: Sequence[str] = (),
    ) -> ChatMessageRecord:
        session_id = await self.ensure_session(session_key)
        row = ChatMessage(
            session_id=session_id,
            role=role,
            content=content,
            citations=list(citations),
            related=list(related),
            graph=graph or {},
            confidence=confidence or {},
            warnings=list(warnings),
        )
        self.s.add(row)
        await self.s.flush()
        await self.s.refresh(row)
        return ChatMessageRecord.from_row(row)

    async def history(self, session_key: str, *, last_n: int = 20) -> list[ChatMessageRecord]:
        session_id = await self.session_id(session_key)
        if session_id is None:
            return []
        rows = (
            (
                await self.s.execute(
                    select(ChatMessage)
                    .where(ChatMessage.session_id == session_id)
                    .order_by(ChatMessage.seq.desc())
                    .limit(last_n)
                )
            )
            .scalars()
            .all()
        )
        return [ChatMessageRecord.from_row(r) for r in reversed(rows)]

    async def clear(self, session_key: str) -> bool:
        session_id = await self.session_id(session_key)
        if session_id is None:
            return False
        await self.s.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
        await self.s.execute(delete(ChatSession).where(ChatSession.id == session_id))
        return True

    async def stats(self) -> dict[str, Any]:
        sessions = (await self.s.execute(select(func.count()).select_from(ChatSession))).scalar_one()
        messages = (await self.s.execute(select(func.count()).select_from(ChatMessage))).scalar_one()
        return {"sessions": int(sessions), "messages": int(messages)}


__all__ = ["ChatRepo"]
