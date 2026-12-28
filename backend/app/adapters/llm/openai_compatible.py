"""OpenAI-compatible chat/embedding adapter (works with OpenAI, DeepSeek, Ollama, vLLM...)."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.adapters.llm.base import ChatResult, ProviderCapabilities
from app.adapters.llm.errors import LLMError, http_status_error
from app.adapters.llm.validation import validate_provider_base_url


class OpenAICompatibleProvider:
    """Minimal client for the `/chat/completions` and `/embeddings` endpoints."""

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str | None = None,
        timeout: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ):
        self._base_url = validate_provider_base_url(base_url)
        self._api_key = (api_key or "").strip() or None
        self._timeout = timeout
        self._transport = transport

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(chat=True, vision=False, embedding=True)

    def _headers(self, *, accept: str = "application/json") -> dict[str, str]:
        headers = {"Content-Type": "application/json", "Accept": accept}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        return headers

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=self._timeout, transport=self._transport)

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> ChatResult:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens

        async with self._client() as client:
            try:
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=payload,
                )
            except httpx.TimeoutException as exc:
                raise LLMError("timeout", "The provider request timed out.") from exc
            except httpx.HTTPError as exc:
                raise LLMError(
                    "network_error", "Unable to reach the provider endpoint."
                ) from exc

        if response.status_code >= 400:
            raise http_status_error(response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError(
                "invalid_response", "The provider returned a non-JSON response."
            ) from exc

        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise LLMError("invalid_response", "The provider returned no choices.")
        message = choices[0].get("message") if isinstance(choices[0], dict) else None
        if not isinstance(message, dict):
            raise LLMError("invalid_response", "The provider returned no message.")
        content = message.get("content")
        if content is None:
            content = ""
        elif not isinstance(content, str):
            content = str(content)

        usage_raw = data.get("usage") if isinstance(data, dict) else None
        token_usage: dict[str, int] | None = None
        if isinstance(usage_raw, dict):
            parsed = {
                str(key): int(value)
                for key, value in usage_raw.items()
                if isinstance(value, (int, float)) and not isinstance(value, bool)
            }
            token_usage = parsed or None

        return ChatResult(
            content=content,
            model=str(data.get("model") or model),
            token_usage=token_usage,
        )

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": True,
        }
        async with self._client() as client:
            try:
                async with client.stream(
                    "POST",
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(accept="text/event-stream"),
                    json=payload,
                ) as response:
                    if response.status_code >= 400:
                        await response.aread()
                        raise http_status_error(response.status_code)
                    async for line in response.aiter_lines():
                        delta = _parse_sse_delta(line)
                        if delta == "[DONE]":
                            break
                        if delta:
                            yield delta
            except LLMError:
                raise
            except httpx.TimeoutException as exc:
                raise LLMError("timeout", "The provider request timed out.") from exc
            except httpx.HTTPError as exc:
                raise LLMError(
                    "network_error", "Unable to reach the provider endpoint."
                ) from exc

    async def embed(self, texts: list[str], *, model: str) -> list[list[float]]:
        if not texts:
            return []
        async with self._client() as client:
            try:
                response = await client.post(
                    f"{self._base_url}/embeddings",
                    headers=self._headers(),
                    json={"model": model, "input": texts},
                )
            except httpx.TimeoutException as exc:
                raise LLMError("timeout", "The embedding request timed out.") from exc
            except httpx.HTTPError as exc:
                raise LLMError(
                    "network_error", "Unable to reach the embedding endpoint."
                ) from exc

        if response.status_code >= 400:
            raise http_status_error(response.status_code)
        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError(
                "invalid_response", "The provider returned a non-JSON response."
            ) from exc

        items = data.get("data") if isinstance(data, dict) else None
        if not isinstance(items, list) or len(items) != len(texts):
            raise LLMError(
                "invalid_response",
                "The embedding response did not match the number of inputs.",
            )
        # Preserve request order when the provider includes an `index` field.
        if all(isinstance(item, dict) and isinstance(item.get("index"), int) for item in items):
            items = sorted(items, key=lambda item: item["index"])

        vectors: list[list[float]] = []
        dimension: int | None = None
        for item in items:
            embedding = item.get("embedding") if isinstance(item, dict) else None
            if not isinstance(embedding, list) or not embedding:
                raise LLMError("invalid_response", "The provider returned an invalid embedding.")
            try:
                vector = [float(value) for value in embedding]
            except (TypeError, ValueError) as exc:
                raise LLMError(
                    "invalid_response", "The provider returned a non-numeric embedding."
                ) from exc
            if dimension is None:
                dimension = len(vector)
            elif len(vector) != dimension:
                raise LLMError(
                    "embedding_dimension_mismatch",
                    "The embedding provider returned vectors with inconsistent dimensions.",
                )
            vectors.append(vector)
        return vectors


def _parse_sse_delta(line: str) -> str | None:
    """Return the text delta, `"[DONE]"`, or None for non-content lines."""
    stripped = line.strip()
    if not stripped or stripped.startswith(":"):
        return None
    if not stripped.startswith("data:"):
        return None
    data = stripped[len("data:") :].strip()
    if not data:
        return None
    if data == "[DONE]":
        return "[DONE]"
    try:
        payload = json.loads(data)
    except ValueError:
        return None
    if not isinstance(payload, dict):
        return None
    choices = payload.get("choices")
    if not isinstance(choices, list) or not choices:
        return None
    first = choices[0]
    if not isinstance(first, dict):
        return None
    delta = first.get("delta")
    if not isinstance(delta, dict):
        return None
    content = delta.get("content")
    return content if isinstance(content, str) and content else None
