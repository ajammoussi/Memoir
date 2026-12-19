"""Deterministic fakes for tests (no network, no models)."""

from __future__ import annotations

from typing import Any

from app.sources.cloud.base import CloudItem, ScanResult


class FakeLLM:
    """Schema-aware canned responses; every call is recorded."""

    def __init__(
        self,
        *,
        answer: str = "Acme churn rose to 4.2% in the first cohort [S1].",
        relations: list[dict] | None = None,
        actions: list[dict] | None = None,
        analysis: dict | None = None,
        summary: str = "A pricing experiment for enterprise accounts.",
        unavailable: bool = False,
    ) -> None:
        self.answer = answer
        self.relations = relations or []
        self.actions = actions or []
        self.analysis = analysis or {
            "intent": "explain",
            "entities": ["Acme"],
            "keywords": ["pricing", "churn"],
            "hop_budget": 1,
            "needs_related": True,
            "modalities": [],
        }
        self.summary = summary
        self.unavailable = unavailable
        self.calls: list[dict[str, Any]] = []

    def _kind(self, schema: dict | None) -> str:
        if not schema:
            return "text"
        props = set((schema.get("properties") or {}).keys())
        if "relations" in props:
            return "relations"
        if "actions" in props:
            return "actions"
        if "answer" in props:
            return "answer"
        if "summary" in props:
            return "summary"
        if "intent" in props:
            return "analysis"
        if "label" in props:
            return "label"
        if "supported" in props:
            return "support"
        return "text"

    async def chat_json(
        self, messages: list[dict], *, schema=None, temperature: float = 0.0, timeout=None, **_
    ) -> dict:
        if self.unavailable:
            from app.domain.errors import LLMUnavailable

            raise LLMUnavailable("fake llm unavailable")
        kind = self._kind(schema)
        self.calls.append({"kind": kind, "messages": messages})
        if kind == "relations":
            return {"relations": self.relations}
        if kind == "actions":
            return {"actions": self.actions}
        if kind == "answer":
            return {"answer": self.answer, "related_notes": [], "uncertainties": []}
        if kind == "summary":
            return {"summary": self.summary}
        if kind == "analysis":
            return dict(self.analysis)
        if kind == "label":
            return {"label": "pricing / churn", "summary": "Pricing documents."}
        if kind == "support":
            return {"supported": True, "reason": "fake"}
        return {}

    async def chat(self, messages: list[dict], **kwargs) -> str:
        if self.unavailable:
            from app.domain.errors import LLMUnavailable

            raise LLMUnavailable("fake llm unavailable")
        self.calls.append({"kind": "text", "messages": messages})
        return self.answer

    async def chat_stream(self, messages: list[dict], **kwargs):
        if self.unavailable:
            from app.domain.errors import LLMUnavailable

            raise LLMUnavailable("fake llm unavailable")
        self.calls.append({"kind": "stream", "messages": messages})
        for index in range(0, len(self.answer), 12):
            yield self.answer[index : index + 12]

    async def generate(self, prompt: str, **kwargs) -> str:
        return self.summary

    async def caption_image(self, image: bytes, mime: str) -> str | None:
        return "A screenshot of a pricing table."

    async def is_available(self) -> bool:
        return not self.unavailable

    async def tags(self) -> list[dict]:
        return []


class FakeCloudProvider:
    """Scripted provider: scan results are returned in order."""

    def __init__(self, scans: list[ScanResult], downloads: dict[str, bytes] | None = None) -> None:
        self.scans = list(scans)
        self.downloads = downloads or {}
        self.download_calls: list[str] = []

    async def scan(self, source) -> ScanResult:
        if len(self.scans) > 1:
            return self.scans.pop(0)
        return self.scans[0] if self.scans else ScanResult()

    async def download(self, item: CloudItem, dest):
        self.download_calls.append(item.provider_file_id)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self.downloads.get(item.provider_file_id, b"fake content"))
        return dest


__all__ = ["FakeCloudProvider", "FakeLLM"]
