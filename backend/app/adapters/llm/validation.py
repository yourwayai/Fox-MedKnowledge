"""Base URL policy for provider endpoints (HTTPS required except loopback)."""

from __future__ import annotations

from urllib.parse import urlparse

from app.adapters.llm.errors import ProviderConfigError

_LOOPBACK_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


def validate_provider_base_url(raw: str) -> str:
    """Validate and normalize a provider base URL.

    Remote endpoints must use HTTPS; plain HTTP is only allowed for loopback
    hosts (local Ollama / vLLM / test servers). Credentials in URLs, query
    strings and fragments are rejected to avoid leaking secrets into logs.
    """
    url = (raw or "").strip()
    if not url:
        raise ProviderConfigError("invalid_url", "Base URL is required.")

    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ProviderConfigError(
            "invalid_url", "Base URL must be a valid http:// or https:// URL."
        )
    if parsed.username or parsed.password:
        raise ProviderConfigError(
            "invalid_url", "Base URL must not contain embedded credentials."
        )
    if parsed.query or parsed.fragment:
        raise ProviderConfigError(
            "invalid_url", "Base URL must not contain a query string or fragment."
        )
    if parsed.scheme == "http" and parsed.hostname.lower() not in _LOOPBACK_HOSTS:
        raise ProviderConfigError(
            "invalid_url",
            "Remote provider URLs must use HTTPS (http:// is only allowed for localhost).",
        )

    path = parsed.path.rstrip("/")
    return f"{parsed.scheme}://{parsed.netloc}{path}"
