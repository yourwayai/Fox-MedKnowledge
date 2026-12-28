"""Reusable fake LLM/embedding provider for tests (no network)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from app.adapters.llm.base import ChatResult, ProviderCapabilities
from app.adapters.llm.errors import LLMError


class FakeLLMProvider:
    def __init__(
        self,
        *,
        dimension: int = 4,
        chat_reply: str = "Grounded answer [1].",
        stream_tokens: list[str] | None = None,
        chat_error: LLMError | None = None,
        embed_error: LLMError | None = None,
        stream_error: LLMError | None = None,
        stream_error_after: int | None = None,
    ):
        self.dimension = dimension
        self.chat_reply = chat_reply
        self.stream_tokens = list(stream_tokens) if stream_tokens is not None else list(chat_reply)
        self.chat_error = chat_error
        self.embed_error = embed_error
        self.stream_error = stream_error
        self.stream_error_after = stream_error_after
        self.chat_calls: list[dict[str, Any]] = []
        self.stream_calls: list[dict[str, Any]] = []
        self.embed_calls: list[dict[str, Any]] = []
        self.stream_closed = 0

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(chat=True, vision=False, embedding=True)

    def vector_for(self, text: str) -> list[float]:
        base = float(len(text) % 5 + 1)
        return [round(base + (index + 1) * 0.1, 4) for index in range(self.dimension)]

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str,
        temperature: float = 0.2,
        max_tokens: int | None = None,
    ) -> ChatResult:
        self.chat_calls.append(
            {
                "messages": messages,
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        )
        if self.chat_error is not None:
            raise self.chat_error
        return ChatResult(
            content=self.chat_reply,
            model=model,
            token_usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        )

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]:
        self.stream_calls.append(
            {"messages": messages, "model": model, "temperature": temperature}
        )
        try:
            for index, token in enumerate(self.stream_tokens):
                if self.stream_error is not None and self.stream_error_after == index:
                    raise self.stream_error
                yield token
        finally:
            self.stream_closed += 1

    async def embed(self, texts: list[str], *, model: str) -> list[list[float]]:
        self.embed_calls.append({"texts": list(texts), "model": model})
        if self.embed_error is not None:
            raise self.embed_error
        return [self.vector_for(text) for text in texts]
