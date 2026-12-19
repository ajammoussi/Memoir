"""Local Ollama client (chat, structured output, vision). No external LLM APIs."""

from __future__ import annotations

import base64
import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from app.domain.errors import LLMUnavailable
from app.settings import Settings, get_settings

log = logging.getLogger("memoir.llm")

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.MULTILINE)


class OllamaClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def _payload(
        self,
        model: str,
        messages: list[dict],
        *,
        schema: dict | None,
        temperature: float,
        num_ctx: int | None,
        stream: bool = False,
    ) -> dict:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "stream": stream,
            "options": {
                "temperature": temperature,
                "num_ctx": num_ctx or self.settings.ollama_num_ctx,
                "num_predict": self.settings.ollama_max_tokens,
            },
        }
        if schema is not None:
            payload["format"] = schema
        return payload

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=8),
        retry=retry_if_exception_type((httpx.TransportError, httpx.HTTPStatusError)),
        reraise=True,
    )
    async def _post(self, path: str, payload: dict, timeout: float) -> dict:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(f"{self.settings.ollama_base_url}{path}", json=payload)
            if response.status_code >= 500:
                raise httpx.HTTPStatusError(
                    f"ollama {response.status_code}", request=response.request, response=response
                )
            if response.status_code != 200:
                raise LLMUnavailable(f"Ollama returned {response.status_code}: {response.text[:300]}")
            return response.json()

    async def chat(
        self,
        messages: list[dict],
        *,
        schema: dict | None = None,
        temperature: float = 0.2,
        timeout: float | None = None,
        num_ctx: int | None = None,
        model: str | None = None,
    ) -> str:
        payload = self._payload(
            model or self.settings.ollama_chat_model,
            messages,
            schema=schema,
            temperature=temperature,
            num_ctx=num_ctx,
        )
        try:
            data = await self._post("/api/chat", payload, timeout or self.settings.ollama_timeout_s)
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise LLMUnavailable(f"Ollama unavailable: {exc}") from exc
        content = (data.get("message") or {}).get("content", "")
        if not content.strip():
            raise LLMUnavailable("Ollama returned an empty message")
        return content

    async def chat_stream(
        self,
        messages: list[dict],
        *,
        temperature: float = 0.2,
        timeout: float | None = None,
        model: str | None = None,
    ) -> AsyncIterator[str]:
        payload = self._payload(
            model or self.settings.ollama_chat_model,
            messages,
            schema=None,
            temperature=temperature,
            num_ctx=None,
            stream=True,
        )
        try:
            async with httpx.AsyncClient(timeout=timeout or self.settings.ollama_timeout_s) as client:
                async with client.stream(
                    "POST", f"{self.settings.ollama_base_url}/api/chat", json=payload
                ) as response:
                    if response.status_code != 200:
                        body = (await response.aread()).decode("utf-8", errors="replace")
                        raise LLMUnavailable(
                            f"Ollama returned {response.status_code}: {body[:300]}"
                        )
                    async for line in response.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            chunk = json.loads(line)
                        except json.JSONDecodeError:
                            continue
                        if chunk.get("error"):
                            raise LLMUnavailable(f"Ollama error: {chunk['error']}")
                        content = (chunk.get("message") or {}).get("content", "")
                        if content:
                            yield content
                        if chunk.get("done"):
                            break
        except httpx.TransportError as exc:
            raise LLMUnavailable(f"Ollama unavailable: {exc}") from exc

    async def chat_json(
        self,
        messages: list[dict],
        *,
        schema: dict | None,
        temperature: float = 0.0,
        timeout: float | None = None,
    ) -> dict:
        raw = await self.chat(
            messages, schema=schema, temperature=temperature, timeout=timeout
        )
        return parse_json_object(raw)

    async def generate(
        self,
        prompt: str,
        *,
        model: str | None = None,
        images: list[bytes] | None = None,
        temperature: float = 0.0,
        timeout: float | None = None,
        schema: dict | None = None,
    ) -> str:
        payload: dict[str, Any] = {
            "model": model or self.settings.ollama_chat_model,
            "prompt": prompt,
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": self.settings.ollama_num_ctx,
                "num_predict": self.settings.ollama_max_tokens,
            },
        }
        if schema is not None:
            payload["format"] = schema
        if images:
            payload["images"] = [base64.b64encode(image).decode("ascii") for image in images]
        try:
            data = await self._post("/api/generate", payload, timeout or self.settings.ollama_timeout_s)
        except (httpx.TransportError, httpx.HTTPStatusError) as exc:
            raise LLMUnavailable(f"Ollama unavailable: {exc}") from exc
        return data.get("response", "")

    async def caption_image(self, image: bytes, mime: str) -> str | None:
        if not self.settings.vlm_enabled:
            return None
        prompt = (
            "Describe this image for a searchable workspace index. If it contains text, transcribe it "
            "verbatim. Answer in two short sentences, no markdown."
        )
        try:
            text = await self.generate(
                prompt,
                model=self.settings.ollama_vlm_model,
                images=[image],
                temperature=0.0,
                timeout=180.0,
            )
        except LLMUnavailable:
            return None
        return text.strip() or None

    async def is_available(self) -> bool:
        try:
            async with httpx.AsyncClient(timeout=2.0) as client:
                response = await client.get(f"{self.settings.ollama_base_url}/api/tags")
                return response.status_code == 200
        except Exception:
            return False

    async def tags(self) -> list[dict]:
        async with httpx.AsyncClient(timeout=5.0) as client:
            response = await client.get(f"{self.settings.ollama_base_url}/api/tags")
            response.raise_for_status()
            return response.json().get("models", [])


def parse_json_object(raw: str) -> dict:
    text = _FENCE_RE.sub("", raw.strip())
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise LLMUnavailable("model did not return JSON") from None
        try:
            data = json.loads(text[start : end + 1])
        except json.JSONDecodeError as exc:
            raise LLMUnavailable("model returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise LLMUnavailable("model returned non-object JSON")
    return data


_llm: OllamaClient | None = None


def get_llm() -> OllamaClient:
    global _llm
    if _llm is None:
        _llm = OllamaClient()
    return _llm


__all__ = ["OllamaClient", "get_llm", "parse_json_object"]
