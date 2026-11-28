"""Chat endpoint, session history and session reset."""

from __future__ import annotations

from fastapi import APIRouter, Query

from app.api import mappers
from app.api.deps import IndexDep, LLMDep, ReposDep, RuntimeDep, SettingsDep
from app.api.schemas import ChatHistory, ChatRequest, ChatResponse, MessageView
from app.domain.errors import IndexUnavailable, LLMUnavailable
from app.retrieval.answer import answer_question

router = APIRouter(tags=["chat"])


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    repos: ReposDep,
    index: IndexDep,
    runtime: RuntimeDep,
    llm: LLMDep,
    settings: SettingsDep,
) -> ChatResponse:
    try:
        result = await answer_question(
            request.query,
            repos=repos,
            index=index,
            runtime=runtime,
            llm=llm,
            settings=settings,
            session_id=request.session_id,
            top_k=request.top_k,
        )
    except LLMUnavailable as exc:
        raise LLMUnavailable(
            "LLM unavailable; retrieval-only results are available at /api/search", detail={"reason": str(exc)}
        ) from exc
    except IndexUnavailable:
        raise
    except Exception as exc:
        raise IndexUnavailable(f"retrieval unavailable: {exc}") from exc

    return ChatResponse(
        message_id=result.message_id,
        session_id=result.session_id,
        answer=result.answer,
        citations=[mappers.citation_view(citation) for citation in result.citations],
        sources=[mappers.source_ref(doc, score=score, cited=cited) for doc, score, cited in result.sources()],
        related_documents=[mappers.related_document(brief) for brief in result.related],
        graph=mappers.graph_view(result.graph),
        confidence=mappers.confidence_view(result.confidence),
        warnings=result.warnings,
        missing=result.missing,
    )


@router.get("/chat/sessions/{session_id}", response_model=ChatHistory)
async def chat_history(
    session_id: str, repos: ReposDep, last_n: int = Query(default=20, ge=1, le=200)
) -> ChatHistory:
    messages = await repos.chat.history(session_id, last_n=last_n)
    return ChatHistory(
        session_id=session_id,
        messages=[
            MessageView(
                id=message.id,
                role=message.role,
                content=message.content,
                citations=message.citations,
                related=message.related,
                graph=message.graph,
                confidence=message.confidence,
                warnings=list(message.warnings),
                created_at=message.created_at,
            )
            for message in messages
        ],
    )


@router.delete("/chat/sessions/{session_id}")
async def clear_chat(session_id: str, repos: ReposDep) -> dict:
    await repos.chat.clear(session_id)
    return {"status": "cleared"}


__all__ = ["router"]
