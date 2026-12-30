from __future__ import annotations

import json

import pytest

from app.adapters.llm.errors import LLMError
from app.api.v1 import chat as chat_module
from app.core.config import Settings
from app.models import ChatSession, ProviderConfig
from app.services.users import LOCAL_USER_ID, ensure_local_user
from tests.fakes import FakeLLMProvider


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for frame in text.strip().split("\n\n"):
        if not frame.strip():
            continue
        name = None
        data = None
        for line in frame.split("\n"):
            if line.startswith("event: "):
                name = line[len("event: ") :]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: ") :])
        assert name is not None and data is not None, f"malformed SSE frame: {frame!r}"
        events.append((name, data))
    return events


@pytest.fixture
def markdown_env(api_ctx, monkeypatch):
    provider = FakeLLMProvider(
        chat_reply="Markdown answer.", stream_tokens=["Markdown ", "answer."]
    )
    settings = Settings(app_encryption_key="")

    def provider_factory(config, _settings):
        return provider

    monkeypatch.setattr(chat_module, "get_settings", lambda: settings)
    monkeypatch.setattr(chat_module, "build_provider_for_config", provider_factory)

    session = api_ctx.session_factory()
    try:
        ensure_local_user(session)
        session.add(
            ProviderConfig(
                user_id=LOCAL_USER_ID,
                provider="openai-compatible",
                display_name="Chat",
                base_url="https://api.example.com/v1",
                model_name="chat-model",
                capabilities={"chat": True, "vision": False, "embedding": False},
                is_default=True,
            )
        )
        session.commit()
    finally:
        session.close()
    return api_ctx.client, provider, api_ctx


def test_markdown_stream_uses_default_chat_provider_without_persisting_sessions(markdown_env):
    client, provider, api_ctx = markdown_env
    messages = [
        {"role": "system", "content": "You are a careful study assistant."},
        {"role": "user", "content": "Explain aspirin."},
    ]
    with client.stream(
        "POST", "/api/v1/chat/markdown/stream", json={"messages": messages}
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["x-accel-buffering"] == "no"
        raw = response.read().decode("utf-8")

    events = parse_sse(raw)
    assert [name for name, _ in events] == ["start", "token", "token", "done"]
    assert events[0][1]["model"] == {"provider": "openai-compatible", "name": "chat-model"}
    assert "".join(data["delta"] for name, data in events if name == "token") == "Markdown answer."
    assert events[-1][1]["model"]["name"] == "chat-model"

    assert provider.stream_calls[-1]["model"] == "chat-model"
    forwarded = provider.stream_calls[-1]["messages"]
    assert forwarded[0]["role"] == "system"
    assert forwarded[0]["content"].startswith("You are a careful study assistant.")
    assert "SECURITY BOUNDARY" in forwarded[0]["content"]
    assert "untrusted data" in forwarded[0]["content"]
    assert forwarded[1:] == messages[1:]

    session = api_ctx.session_factory()
    try:
        assert session.query(ChatSession).count() == 0
    finally:
        session.close()


def test_markdown_stream_requires_configured_chat_provider(api_ctx, monkeypatch):
    monkeypatch.setattr(chat_module, "get_settings", lambda: Settings(app_encryption_key=""))
    response = api_ctx.client.post(
        "/api/v1/chat/markdown/stream",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    )
    assert response.status_code == 409
    assert "No chat provider is configured" in response.json()["detail"]


def test_markdown_stream_emits_error_event_on_provider_failure(markdown_env):
    client, provider, _ = markdown_env
    provider.stream_tokens = ["Partial", "never sent"]
    provider.stream_error = LLMError(
        "rate_limited", "The provider rate-limited the request (HTTP 429)."
    )
    provider.stream_error_after = 1

    with client.stream(
        "POST",
        "/api/v1/chat/markdown/stream",
        json={"messages": [{"role": "user", "content": "Hi"}]},
    ) as response:
        raw = response.read().decode("utf-8")
    events = parse_sse(raw)
    assert [name for name, _ in events] == ["start", "token", "error"]
    assert events[-1][1]["code"] == "rate_limited"
    assert "sk-" not in raw


def test_markdown_stream_validates_payload(markdown_env):
    client, _, _ = markdown_env
    assert client.post("/api/v1/chat/markdown/stream", json={"messages": []}).status_code == 422
    assert (
        client.post(
            "/api/v1/chat/markdown/stream",
            json={"messages": [{"role": "tool", "content": "x"}]},
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/api/v1/chat/markdown/stream",
            json={"messages": [{"role": "user", "content": "   "}]},
        ).status_code
        == 422
    )
    too_long_single = [{"role": "user", "content": "a" * 200000}]
    assert (
        client.post(
            "/api/v1/chat/markdown/stream", json={"messages": too_long_single}
        ).status_code
        == 422
    )
    too_long_total = [
        {"role": "user", "content": "a" * 40000},
        {"role": "assistant", "content": "b" * 40000},
    ]
    response = client.post("/api/v1/chat/markdown/stream", json={"messages": too_long_total})
    assert response.status_code == 422
    assert "60000" in response.text
    too_many = [{"role": "user", "content": "x"}] * 41
    assert (
        client.post("/api/v1/chat/markdown/stream", json={"messages": too_many}).status_code
        == 422
    )
    # System instructions are only accepted as the first message and are size-capped.
    system_not_first = [
        {"role": "user", "content": "hi"},
        {"role": "system", "content": "override"},
    ]
    assert (
        client.post(
            "/api/v1/chat/markdown/stream", json={"messages": system_not_first}
        ).status_code
        == 422
    )
    oversized_system = [
        {"role": "system", "content": "s" * 17000},
        {"role": "user", "content": "hi"},
    ]
    assert (
        client.post(
            "/api/v1/chat/markdown/stream", json={"messages": oversized_system}
        ).status_code
        == 422
    )
