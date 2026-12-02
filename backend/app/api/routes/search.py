"""Hybrid search endpoint (no LLM synthesis)."""

from __future__ import annotations

from fastapi import APIRouter

from app.api import mappers
from app.api.deps import IndexDep, LLMDep, ReposDep, RuntimeDep, SettingsDep
from app.api.schemas import SearchHitView, SearchRequest, SearchResponse
from app.domain.errors import IndexUnavailable
from app.retrieval.answer import search_documents

router = APIRouter(tags=["search"])


@router.post("/search", response_model=SearchResponse)
async def search(
    request: SearchRequest,
    repos: ReposDep,
    index: IndexDep,
    runtime: RuntimeDep,
    llm: LLMDep,
    settings: SettingsDep,
) -> SearchResponse:
    try:
        result = await search_documents(
            request.query,
            repos=repos,
            index=index,
            runtime=runtime,
            llm=llm,
            settings=settings,
            top_k=request.top_k,
        )
    except Exception as exc:
        raise IndexUnavailable(f"search index unavailable: {exc}") from exc
    return SearchResponse(
        query=result.query,
        results=[
            SearchHitView(
                doc_id=hit.doc.id,
                chunk_id=hit.chunk.id,
                file_name=mappers.file_name_of(hit.doc.rel_path),
                title=hit.doc.title,
                modality=hit.doc.modality,
                section=" > ".join(hit.chunk.section_path),
                page=hit.chunk.page_start,
                chunk_text=hit.chunk.text,
                score=hit.score,
                dense_score=hit.dense_score,
                sparse_score=hit.sparse_score,
                rerank_score=hit.rerank_score,
            )
            for hit in result.hits
        ],
        related_documents=[mappers.related_document(brief) for brief in result.related],
        graph=mappers.graph_view(result.graph),
    )


__all__ = ["router"]
