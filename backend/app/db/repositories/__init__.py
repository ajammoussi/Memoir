"""Repository bundle shared by API handlers and worker jobs."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.repositories.cache import CacheRepo, EventsRepo
from app.db.repositories.chat import ChatRepo
from app.db.repositories.chunks import ChunksRepo
from app.db.repositories.collections import ActionsRepo, CollectionsRepo
from app.db.repositories.documents import DocumentsRepo
from app.db.repositories.graph import GraphRepo
from app.db.repositories.jobs import JobsRepo
from app.db.repositories.sources import SourcesRepo


@dataclass(frozen=True)
class Repos:
    documents: DocumentsRepo
    chunks: ChunksRepo
    graph: GraphRepo
    collections: CollectionsRepo
    actions: ActionsRepo
    jobs: JobsRepo
    chat: ChatRepo
    sources: SourcesRepo
    cache: CacheRepo
    events: EventsRepo

    @classmethod
    def from_session(cls, session: AsyncSession) -> Repos:
        return cls(
            documents=DocumentsRepo(session),
            chunks=ChunksRepo(session),
            graph=GraphRepo(session),
            collections=CollectionsRepo(session),
            actions=ActionsRepo(session),
            jobs=JobsRepo(session),
            chat=ChatRepo(session),
            sources=SourcesRepo(session),
            cache=CacheRepo(session),
            events=EventsRepo(session),
        )


__all__ = ["Repos"]
