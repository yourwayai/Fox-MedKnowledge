from collections.abc import AsyncIterator
from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class ProviderCapabilities:
    chat: bool = True
    vision: bool = False
    embedding: bool = False


class LLMProvider(Protocol):
    """Adapter interface for user-configured LLM and embedding endpoints."""

    def capabilities(self) -> ProviderCapabilities: ...

    async def stream_chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str,
        temperature: float = 0.2,
    ) -> AsyncIterator[str]: ...

    async def embed(self, texts: list[str], *, model: str) -> list[list[float]]: ...
