from __future__ import annotations

import uuid

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select

from app.api.v1 import settings as settings_module
from app.core.config import Settings
from app.core.security import decrypt_secret
from app.models import Document, Job, ProviderConfig
from app.services.users import ensure_local_user

SECRET = "sk-test-secret-1234567890"
MASKED = "sk-••••••••7890"


@pytest.fixture
def fernet_key() -> str:
    return Fernet.generate_key().decode("utf-8")


@pytest.fixture
def settings_override(api_ctx, monkeypatch, fernet_key, tmp_path):
    def apply(**overrides):
        values = {
            "app_encryption_key": fernet_key,
            "qdrant_url": "",
            "qdrant_local_path": str(tmp_path / "qdrant"),
        }
        values.update(overrides)
        settings = Settings(**values)
        monkeypatch.setattr(settings_module, "get_settings", lambda: settings)
        return settings

    return apply


def _create(client, **overrides):
    payload = {
        "provider": "openai-compatible",
        "display_name": "My Chat",
        "base_url": "https://api.example.com/v1",
        "model_name": "gpt-test",
        "api_key": SECRET,
        "capabilities": ["chat"],
    }
    payload.update(overrides)
    return client.post("/api/v1/settings/providers", json=payload)


def test_create_provider_encrypts_key_and_never_returns_plaintext(
    api_ctx, settings_override, fernet_key, caplog
):
    settings_override()

    response = _create(api_ctx.client)
    assert response.status_code == 201
    body = response.json()
    assert SECRET not in response.text
    assert body["provider"] == "openai-compatible"
    assert body["base_url"] == "https://api.example.com/v1"
    assert body["model_name"] == "gpt-test"
    assert body["capabilities"] == ["chat"]
    assert body["has_api_key"] is True
    assert body["api_key_masked"] == MASKED
    assert body["is_default"] is True
    assert body["is_default_embedding"] is False

    session = api_ctx.session_factory()
    try:
        config = session.get(ProviderConfig, uuid.UUID(body["id"]))
        assert config is not None
        assert config.encrypted_api_key is not None
        assert SECRET.encode("utf-8") not in config.encrypted_api_key
        assert decrypt_secret(bytes(config.encrypted_api_key), fernet_key) == SECRET
        assert config.capabilities["chat"] is True
        assert config.capabilities["embedding"] is False
        assert config.capabilities["api_key_hint"] == MASKED
    finally:
        session.close()

    listing = api_ctx.client.get("/api/v1/settings/providers")
    assert listing.status_code == 200
    assert SECRET not in listing.text
    assert listing.json()[0]["api_key_masked"] == MASKED
    assert SECRET not in caplog.text


def test_provider_defaults_chat_and_embedding_independently(api_ctx, settings_override):
    settings_override()

    first = _create(
        api_ctx.client,
        display_name="Primary Chat",
        capabilities=["chat"],
    ).json()
    assert first["is_default"] is True
    assert first["is_default_embedding"] is False

    # Second chat-only config does not steal the chat default automatically.
    second = _create(
        api_ctx.client,
        display_name="Local Chat",
        base_url="http://localhost:11434/v1",
        model_name="llama3",
        api_key=None,
        capabilities=["chat"],
    ).json()
    assert second["is_default"] is False
    assert second["has_api_key"] is False
    assert second["api_key_masked"] is None

    # Dedicated embedding config becomes the embedding default automatically.
    embed = _create(
        api_ctx.client,
        display_name="Embedding Only",
        model_name="bge-m3",
        capabilities=["embedding"],
        embedding_dimension=4,
    ).json()
    assert embed["is_default"] is False
    assert embed["is_default_embedding"] is True
    assert embed["embedding_dimension"] == 4

    # Making the second config the chat default clears the first one's chat default only.
    patched = api_ctx.client.patch(
        f"/api/v1/settings/providers/{second['id']}", json={"is_default": True}
    )
    assert patched.status_code == 200
    assert patched.json()["is_default"] is True

    configs = {item["id"]: item for item in api_ctx.client.get("/api/v1/settings/providers").json()}
    assert configs[first["id"]]["is_default"] is False
    assert configs[first["id"]]["is_default_embedding"] is False
    assert configs[embed["id"]]["is_default_embedding"] is True


def test_provider_update_key_rotation_clear_and_validation(api_ctx, settings_override):
    settings_override()
    created = _create(api_ctx.client).json()
    config_id = created["id"]

    # Rotate API key: masked hint updates, plaintext never returned.
    rotated = api_ctx.client.patch(
        f"/api/v1/settings/providers/{config_id}", json={"api_key": "sk-rotated-key-ABCD9999"}
    )
    assert rotated.status_code == 200
    assert rotated.json()["api_key_masked"] == "sk-••••••••9999"
    assert "sk-rotated-key-ABCD9999" not in rotated.text

    # Clear API key explicitly.
    cleared = api_ctx.client.patch(
        f"/api/v1/settings/providers/{config_id}", json={"clear_api_key": True}
    )
    assert cleared.status_code == 200
    assert cleared.json()["has_api_key"] is False
    assert cleared.json()["api_key_masked"] is None

    # Remote plain HTTP is rejected with a clear message.
    bad_url = api_ctx.client.patch(
        f"/api/v1/settings/providers/{config_id}",
        json={"base_url": "http://api.example.com/v1"},
    )
    assert bad_url.status_code == 422
    assert "HTTPS" in bad_url.json()["detail"]

    # Empty capabilities are rejected.
    bad_caps = api_ctx.client.patch(
        f"/api/v1/settings/providers/{config_id}", json={"capabilities": []}
    )
    assert bad_caps.status_code == 422

    # Unsupported provider is rejected.
    unsupported = api_ctx.client.patch(
        f"/api/v1/settings/providers/{config_id}", json={"provider": "anthropic"}
    )
    assert unsupported.status_code == 400
    assert "openai-compatible" in unsupported.json()["detail"]

    # Missing/unknown config returns 404.
    assert (
        api_ctx.client.patch(
            f"/api/v1/settings/providers/{uuid.uuid4()}", json={"display_name": "x"}
        ).status_code
        == 404
    )


def test_provider_creation_requires_encryption_key_only_when_saving_a_key(
    api_ctx, settings_override
):
    settings_override(app_encryption_key="")

    with_key = _create(api_ctx.client, display_name="Needs Key")
    assert with_key.status_code == 503
    assert "APP_ENCRYPTION_KEY" in with_key.json()["detail"]

    without_key = _create(
        api_ctx.client,
        display_name="Local Ollama",
        base_url="http://127.0.0.1:11434/v1",
        model_name="llama3",
        api_key=None,
    )
    assert without_key.status_code == 201
    assert without_key.json()["has_api_key"] is False


def test_provider_connection_test_endpoint(api_ctx, settings_override, monkeypatch):
    settings_override()
    created = _create(api_ctx.client).json()

    calls = []

    async def fake_test(config, settings):
        calls.append(config.id)
        if config.model_name == "broken":
            return {
                "ok": False,
                "error_code": "authentication_failed",
                "message": "The provider rejected the API key (HTTP 401/403).",
                "latency_ms": 12,
                "model": config.model_name,
            }
        return {
            "ok": True,
            "error_code": None,
            "message": "Connection successful.",
            "latency_ms": 25,
            "model": config.model_name,
        }

    monkeypatch.setattr(settings_module, "test_provider_connection", fake_test)

    ok = api_ctx.client.post(f"/api/v1/settings/providers/{created['id']}/test")
    assert ok.status_code == 200
    assert ok.json()["ok"] is True
    assert ok.json()["model"] == "gpt-test"
    assert len(calls) == 1

    api_ctx.client.patch(
        f"/api/v1/settings/providers/{created['id']}", json={"model_name": "broken"}
    )
    failed = api_ctx.client.post(f"/api/v1/settings/providers/{created['id']}/test")
    assert failed.status_code == 200
    assert failed.json()["ok"] is False
    assert failed.json()["error_code"] == "authentication_failed"

    assert (
        api_ctx.client.post(f"/api/v1/settings/providers/{uuid.uuid4()}/test").status_code == 404
    )


def test_delete_provider_promotes_replacement_default(api_ctx, settings_override):
    settings_override()
    first = _create(api_ctx.client, display_name="First").json()
    second = _create(api_ctx.client, display_name="Second").json()
    assert second["is_default"] is False

    response = api_ctx.client.delete(f"/api/v1/settings/providers/{first['id']}")
    assert response.status_code == 204

    remaining = api_ctx.client.get("/api/v1/settings/providers").json()
    assert len(remaining) == 1
    assert remaining[0]["id"] == second["id"]
    assert remaining[0]["is_default"] is True

    assert api_ctx.client.delete(f"/api/v1/settings/providers/{first['id']}").status_code == 404


def test_embedding_rebuild_drops_collections_and_enqueues_ready_documents(
    api_ctx, settings_override, monkeypatch
):
    settings_override()

    # Without an embedding provider the rebuild is rejected.
    no_provider = api_ctx.client.post("/api/v1/settings/embeddings/rebuild")
    assert no_provider.status_code == 409

    _create(api_ctx.client, display_name="Embed", capabilities=["embedding"], model_name="bge-m3")

    session = api_ctx.session_factory()
    try:
        user = ensure_local_user(session)
        ready = Document(
            user_id=user.id,
            filename="ready.pdf",
            file_size=10,
            sha256="e" * 64,
            storage_key=f"{user.id}/{uuid.uuid4()}/original.pdf",
            status="ready",
            page_count=1,
        )
        failed = Document(
            user_id=user.id,
            filename="failed.pdf",
            file_size=10,
            sha256="f" * 64,
            storage_key=f"{user.id}/{uuid.uuid4()}/original.pdf",
            status="failed",
        )
        session.add_all([ready, failed])
        session.commit()
        ready_id = ready.id
    finally:
        session.close()

    dropped_calls = []

    def fake_drop(*, collection_prefix, model, vector_store=None):
        dropped_calls.append((collection_prefix, model))
        return ["fox_medknowledge_bge_m3_4"]

    monkeypatch.setattr(settings_module, "drop_model_collections", fake_drop)

    response = api_ctx.client.post("/api/v1/settings/embeddings/rebuild")
    assert response.status_code == 202
    body = response.json()
    assert body["documents"] == 1
    assert len(body["jobs"]) == 1
    assert body["collections_dropped"] == ["fox_medknowledge_bge_m3_4"]
    assert dropped_calls == [("fox_medknowledge", "bge-m3")]

    sent = api_ctx.sent[-1]
    assert sent["name"] == "fox_medknowledge.index_document"
    assert sent["args"] == [str(ready_id), body["jobs"][0]]
    assert sent["task_id"] == body["jobs"][0]

    session = api_ctx.session_factory()
    try:
        job = session.get(Job, uuid.UUID(body["jobs"][0]))
        assert job is not None
        assert job.job_type == "index_document"
        assert job.document_id == ready_id
        assert job.status == "queued"
        assert (
            session.scalars(select(Job).where(Job.job_type == "index_document")).all()
            and len(session.scalars(select(Job).where(Job.job_type == "index_document")).all())
            == 1
        )
    finally:
        session.close()
