"""FastAPI dependencies: database session, repositories, index, LLM, runtime."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import get_session
from app.db.repositories import Repos
from app.settings import Settings, get_settings


async def get_repos(session: Annotated[AsyncSession, Depends(get_session)]) -> Repos:
    return Repos.from_session(session)


def get_settings_dep() -> Settings:
    return get_settings()


SessionDep = Annotated[AsyncSession, Depends(get_session)]
ReposDep = Annotated[Repos, Depends(get_repos)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


async def get_index_dep():
    from app.ingestion.indexer import get_index

    return await get_index()


async def get_llm_dep():
    from app.llm.ollama import get_llm

    return get_llm()


async def get_runtime_dep():
    from app.ingestion.embeddings import get_runtime

    return await get_runtime()


IndexDep = Annotated[object, Depends(get_index_dep)]
LLMDep = Annotated[object, Depends(get_llm_dep)]
RuntimeDep = Annotated[object, Depends(get_runtime_dep)]

__all__ = [
    "IndexDep",
    "LLMDep",
    "ReposDep",
    "RuntimeDep",
    "SessionDep",
    "SettingsDep",
    "get_index_dep",
    "get_llm_dep",
    "get_repos",
    "get_runtime_dep",
    "get_session",
    "get_settings_dep",
]
