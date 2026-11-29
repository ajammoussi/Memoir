"""Chat endpoint, SSE streaming, session history and reset."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import AsyncIterator

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from app.api import mappers
from app.api.deps import IndexDep, LLMDep, ReposDep, RuntimeDep, SettingsDep
from app.api.schemas import ChatHistory, ChatRequest, ChatResponse, MessageView
from app.domain.errors import AppError, IndexUnavailable, LLMUnavailable
from app.retrieval.answer import AnswerResult, answer_question
from app.retrieval.streaming import StreamHooks

log = logging.getLogger("memoir.chat")
router = APIRouter(tags=["chat"])


def _chat_response(result: AnswerResult) -> ChatResponse:
    return ChatResponse(
        message_id=result.message_id,
        session_id=result.session_id,
        answer=result.answer,
        citations=[mappers.citation_view(citation) for citation in result.citations],
        sources=[
            mappers.source_ref(doc, score=score, cited=cited)
            for doc, score, cited in result.sources()
        ],
        related_documents=[mappers.related_document(brief) for brief in result.related],
        graph=mappers.graph_view(result.graph),
        confidence=mappers.confidence_view(result.confidence),
        warnings=result.warnings,
        missing=result.missing,
    )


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
            "LLM unavailable; retrieval-only results are available at /api/search",
            detail={"reason": str(exc)},
        ) from exc
    except IndexUnavailable:
        raise
    except Exception as exc:
        raise IndexUnavailable(f"retrieval unavailable: {exc}") from exc

    return _chat_response(result)


@router.post("/chat/stream")
async def chat_stream(
    request: ChatRequest,
    repos: ReposDep,
    index: IndexDep,
    runtime: RuntimeDep,
    llm: LLMDep,
    settings: SettingsDep,
) -> StreamingResponse:
    queue: asyncio.Queue[dict | None] = asyncio.Queue()

    async def push(event: dict) -> None:
        queue.put_nowait(event)

    hooks = StreamHooks(
        on_stage=lambda stage: push({"type": "stage", "stage": stage}),
        on_token=lambda text: push({"type": "token", "text": text}),
        on_reset=lambda: push({"type": "reset"}),
    )

    async def run() -> None:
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
                stream=hooks,
            )
            queue.put_nowait(
                {"type": "done", "message": _chat_response(result).model_dump(mode="json")}
            )
        except LLMUnavailable:
            queue.put_nowait(
                {
                    "type": "error",
                    "code": "llm_unavailable",
                    "message": "The local model is unavailable right now.",
                }
            )
        except AppError as exc:
            queue.put_nowait({"type": "error", "code": exc.code, "message": exc.message})
        except Exception:
            log.exception("streamed chat failed")
            queue.put_nowait(
                {
                    "type": "error",
                    "code": "internal",
                    "message": "The answer could not be generated.",
                }
            )
        finally:
            queue.put_nowait(None)

    task = asyncio.create_task(run())

    async def events() -> AsyncIterator[str]:
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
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
