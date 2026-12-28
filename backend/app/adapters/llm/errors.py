"""Typed provider errors with safe, user-facing messages (never contain API keys)."""

from __future__ import annotations


class LLMError(Exception):
    """An upstream LLM/embedding request failed in a classified way."""

    def __init__(self, code: str, message: str, *, status_code: int | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


class ProviderConfigError(ValueError):
    """Invalid provider configuration (URL policy, unsupported provider, missing key)."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def http_status_error(status_code: int) -> LLMError:
    """Map an upstream HTTP status to a safe classified error."""
    if status_code in (401, 403):
        return LLMError(
            "authentication_failed",
            "The provider rejected the API key (HTTP 401/403).",
            status_code=status_code,
        )
    if status_code == 404:
        return LLMError(
            "model_not_found",
            "The configured model or endpoint was not found (HTTP 404).",
            status_code=status_code,
        )
    if status_code == 429:
        return LLMError(
            "rate_limited",
            "The provider rate-limited the request (HTTP 429).",
            status_code=status_code,
        )
    if status_code in (400, 422):
        return LLMError(
            "bad_request",
            f"The provider rejected the request (HTTP {status_code}).",
            status_code=status_code,
        )
    if status_code >= 500:
        return LLMError(
            "upstream_error",
            f"The provider is unavailable (HTTP {status_code}).",
            status_code=status_code,
        )
    return LLMError(
        "upstream_error",
        f"The provider returned HTTP {status_code}.",
        status_code=status_code,
    )
