"""LLM provider factory (only openai-compatible is implemented in v0.1.0)."""

from __future__ import annotations

import httpx

from app.adapters.llm.base import LLMProvider
from app.adapters.llm.errors import ProviderConfigError
from app.adapters.llm.openai_compatible import OpenAICompatibleProvider


def build_llm_provider(
    provider: str,
    *,
    base_url: str,
    api_key: str | None,
    timeout: float = 60.0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> LLMProvider:
    if provider != "openai-compatible":
        raise ProviderConfigError(
            "unsupported_provider",
            "Only the 'openai-compatible' provider is implemented. Use an OpenAI-compatible "
            "gateway for Anthropic or Gemini models.",
        )
    return OpenAICompatibleProvider(
        base_url=base_url,
        api_key=api_key,
        timeout=timeout,
        transport=transport,
    )
