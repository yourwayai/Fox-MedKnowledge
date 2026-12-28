"""OpenAI-compatible adapter, URL policy and provider error mapping tests."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.adapters.llm.errors import LLMError, ProviderConfigError
from app.adapters.llm.factory import build_llm_provider
from app.adapters.llm.openai_compatible import OpenAICompatibleProvider
from app.adapters.llm.validation import validate_provider_base_url
from app.core.config import Settings
from app.models import ProviderConfig
from app.services.providers.service import test_provider_connection as check_provider_connection

SECRET = "sk-test-secret-1234567890"


def _transport(handler):
    return httpx.MockTransport(handler)


def test_url_policy_requires_https_except_loopback():
    assert validate_provider_base_url("https://api.example.com/v1/") == "https://api.example.com/v1"
    assert validate_provider_base_url("http://localhost:11434/v1") == "http://localhost:11434/v1"
    assert validate_provider_base_url("http://127.0.0.1:8000/v1") == "http://127.0.0.1:8000/v1"

    for bad in (
        "http://api.example.com/v1",
        "https://user:pass@api.example.com/v1",
        "https://api.example.com/v1?key=abc",
        "ftp://example.com/v1",
        "",
        "not-a-url",
    ):
        with pytest.raises(ProviderConfigError) as excinfo:
            validate_provider_base_url(bad)
        assert excinfo.value.code == "invalid_url"
        assert "pass" not in excinfo.value.message


def test_factory_rejects_unimplemented_provider():
    with pytest.raises(ProviderConfigError) as excinfo:
        build_llm_provider("anthropic", base_url="https://api.example.com", api_key=None)
    assert excinfo.value.code == "unsupported_provider"


def test_chat_success_sends_bearer_header_and_parses_usage():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["auth"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "choices": [{"message": {"role": "assistant", "content": "OK"}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4},
            },
        )

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(handler),
    )
    result = asyncio.run(
        provider.chat(
            [{"role": "user", "content": "hi"}],
            model="test-model",
            temperature=0.1,
            max_tokens=5,
        )
    )
    assert result.content == "OK"
    assert result.model == "test-model"
    assert result.token_usage == {"prompt_tokens": 3, "completion_tokens": 1, "total_tokens": 4}
    assert captured["url"] == "https://api.example.com/v1/chat/completions"
    assert captured["auth"] == f"Bearer {SECRET}"
    assert captured["body"]["stream"] is False
    assert captured["body"]["max_tokens"] == 5


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, "authentication_failed"),
        (403, "authentication_failed"),
        (404, "model_not_found"),
        (429, "rate_limited"),
        (400, "bad_request"),
        (500, "upstream_error"),
    ],
)
def test_chat_maps_http_errors_without_leaking_key(status, code):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": f"bad key {SECRET}"}})

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(handler),
    )
    with pytest.raises(LLMError) as excinfo:
        asyncio.run(provider.chat([{"role": "user", "content": "hi"}], model="m"))
    assert excinfo.value.code == code
    assert excinfo.value.status_code == status
    assert SECRET not in excinfo.value.message
    assert SECRET not in str(excinfo.value)


def test_chat_maps_timeout_network_and_invalid_json():
    def timeout_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(timeout_handler),
    )
    with pytest.raises(LLMError) as excinfo:
        asyncio.run(provider.chat([{"role": "user", "content": "hi"}], model="m"))
    assert excinfo.value.code == "timeout"

    def network_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("unreachable", request=request)

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(network_handler),
    )
    with pytest.raises(LLMError) as excinfo:
        asyncio.run(provider.chat([{"role": "user", "content": "hi"}], model="m"))
    assert excinfo.value.code == "network_error"

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(lambda request: httpx.Response(200, text="not json")),
    )
    with pytest.raises(LLMError) as excinfo:
        asyncio.run(provider.chat([{"role": "user", "content": "hi"}], model="m"))
    assert excinfo.value.code == "invalid_response"


def test_stream_chat_parses_sse_deltas_and_ignores_noise():
    body = "\n".join(
        [
            ": keep-alive",
            "",
            'data: {"choices":[{"delta":{"role":"assistant"}}]}',
            "",
            'data: {"choices":[{"delta":{"content":"Hel"}}]}',
            "data: not-json",
            'data: {"choices":[{"delta":{"content":"lo"}}]}',
            "",
            "data: [DONE]",
            'data: {"choices":[{"delta":{"content":"ignored"}}]}',
        ]
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(handler),
    )

    async def collect():
        messages = [{"role": "user", "content": "hi"}]
        return [token async for token in provider.stream_chat(messages, model="m")]

    assert asyncio.run(collect()) == ["Hel", "lo"]


def test_stream_chat_maps_error_status():
    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(lambda request: httpx.Response(429, json={"error": "rate"})),
    )

    async def consume():
        messages = [{"role": "user", "content": "hi"}]
        return [token async for token in provider.stream_chat(messages, model="m")]

    with pytest.raises(LLMError) as excinfo:
        asyncio.run(consume())
    assert excinfo.value.code == "rate_limited"


def test_embed_preserves_order_and_validates_dimensions():
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 1, "embedding": [0.5, 0.6]},
                    {"index": 0, "embedding": [0.1, 0.2]},
                ]
            },
        )

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(handler),
    )
    vectors = asyncio.run(provider.embed(["first", "second"], model="embed-model"))
    assert vectors == [[0.1, 0.2], [0.5, 0.6]]
    assert captured["url"] == "https://api.example.com/v1/embeddings"
    assert captured["body"] == {"model": "embed-model", "input": ["first", "second"]}

    def inconsistent(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": 0, "embedding": [0.1, 0.2]},
                    {"index": 1, "embedding": [0.3]},
                ]
            },
        )

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(inconsistent),
    )
    with pytest.raises(LLMError) as excinfo:
        asyncio.run(provider.embed(["a", "b"], model="embed-model"))
    assert excinfo.value.code == "embedding_dimension_mismatch"

    def wrong_count(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"data": [{"index": 0, "embedding": [0.1]}]})

    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(wrong_count),
    )
    with pytest.raises(LLMError) as excinfo:
        asyncio.run(provider.embed(["a", "b"], model="embed-model"))
    assert excinfo.value.code == "invalid_response"

    # Empty input never hits the network.
    provider = OpenAICompatibleProvider(
        base_url="https://api.example.com/v1",
        api_key=SECRET,
        transport=_transport(lambda request: pytest.fail("should not call provider")),
    )
    assert asyncio.run(provider.embed([], model="embed-model")) == []


def test_test_provider_connection_reports_ok_and_classified_failures():
    config = ProviderConfig(
        id=__import__("uuid").uuid4(),
        user_id=__import__("uuid").uuid4(),
        provider="openai-compatible",
        display_name="Test",
        base_url="https://api.example.com/v1",
        model_name="test-model",
        capabilities={"chat": True, "vision": False, "embedding": False},
    )
    settings = Settings(app_encryption_key="")

    def ok_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"model": "test-model", "choices": [{"message": {"content": "OK"}}]},
        )

    ok = asyncio.run(
        check_provider_connection(config, settings, transport=_transport(ok_handler))
    )
    assert ok["ok"] is True
    assert ok["error_code"] is None
    assert ok["model"] == "test-model"
    assert ok["latency_ms"] >= 0

    def auth_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": "bad key"})

    failed = asyncio.run(
        check_provider_connection(config, settings, transport=_transport(auth_handler))
    )
    assert failed["ok"] is False
    assert failed["error_code"] == "authentication_failed"
    assert "API key" in failed["message"]
