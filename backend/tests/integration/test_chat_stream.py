from __future__ import annotations

import json

import httpx
import pytest

from app.api.deps import get_llm_dep
from app.db.base import SessionFactory
from app.db.repositories import Repos
from tests.fakes import FakeLLM
from tests.integration.test_chat import _prepare

pytestmark = pytest.mark.integration


async def test_chat_stream_emits_stages_tokens_and_done(workspace, monkeypatch):
    _, _, settings = workspace
    monkeypatch.setattr(settings, "gliner_enabled", False)
    await _prepare(workspace)

    llm = FakeLLM(answer="Acme churn reached 4.2% after the pricing change [S1].")
    from app.main import app

    app.dependency_overrides[get_llm_dep] = lambda: llm
    try:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/chat/stream",
                json={"query": "How did pricing affect churn?", "session_id": "stream-test"},
            )
        assert response.status_code == 200
        events = [
            json.loads(line.removeprefix("data: "))
            for line in response.text.splitlines()
            if line.startswith("data: ")
        ]
    finally:
        app.dependency_overrides.pop(get_llm_dep, None)

    assert events[0] == {"type": "stage", "stage": "searching"}
    assert any(event["type"] == "token" for event in events)
    assert any(event["type"] == "stage" and event["stage"] == "writing" for event in events)
    done = [event for event in events if event["type"] == "done"]
    assert len(done) == 1
    message = done[0]["message"]
    assert "4.2%" in message["answer"]
    assert message["citations"]

    async with SessionFactory() as session:
        repos = Repos.from_session(session)
        history = await repos.chat.history("stream-test", last_n=10)
    assert history[-1].role == "assistant"
    assert "4.2%" in history[-1].content
