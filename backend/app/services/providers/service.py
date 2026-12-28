"""Provider configuration service: validation, encryption, defaults and connection test."""

from __future__ import annotations

import time
import uuid
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm.base import LLMProvider
from app.adapters.llm.errors import LLMError, ProviderConfigError
from app.adapters.llm.factory import build_llm_provider
from app.adapters.llm.validation import validate_provider_base_url
from app.core.config import Settings
from app.core.security import decrypt_secret, encrypt_secret
from app.models import ProviderConfig

SUPPORTED_PROVIDERS = frozenset({"openai-compatible"})
CAPABILITY_NAMES = ("chat", "vision", "embedding")


def capability_flags(config: ProviderConfig) -> dict[str, bool]:
    raw = config.capabilities
    if isinstance(raw, list):
        raw = {str(item): True for item in raw}
    if not isinstance(raw, dict):
        raw = {}
    return {name: bool(raw.get(name, False)) for name in CAPABILITY_NAMES}


def capability_list(config: ProviderConfig) -> list[str]:
    flags = capability_flags(config)
    return [name for name in CAPABILITY_NAMES if flags[name]]


def embedding_dimension(config: ProviderConfig) -> int | None:
    raw = config.capabilities
    if isinstance(raw, dict):
        value = raw.get("embedding_dimension")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and int(value) > 0:
            return int(value)
    return None


def set_embedding_dimension(config: ProviderConfig, dimension: int) -> None:
    raw = config.capabilities if isinstance(config.capabilities, dict) else {}
    updated = dict(raw)
    updated["embedding_dimension"] = int(dimension)
    config.capabilities = updated


def api_key_hint(config: ProviderConfig) -> str | None:
    raw = config.capabilities
    if isinstance(raw, dict):
        hint = raw.get("api_key_hint")
        if isinstance(hint, str) and hint:
            return hint
    return None


def mask_api_key(api_key: str) -> str:
    key = api_key.strip()
    if len(key) <= 4:
        return "••••"
    prefix = key[:3] if len(key) > 8 else ""
    return f"{prefix}••••••••{key[-4:]}"


def build_capability_payload(
    capabilities: list[str],
    *,
    embedding_dimension_value: int | None = None,
    api_key_hint_value: str | None = None,
    existing: dict[str, Any] | None = None,
) -> dict[str, Any]:
    caps = set(capabilities)
    payload: dict[str, Any] = {name: name in caps for name in CAPABILITY_NAMES}
    if "embedding" in caps and embedding_dimension_value is not None:
        payload["embedding_dimension"] = int(embedding_dimension_value)
    if api_key_hint_value is not None:
        payload["api_key_hint"] = api_key_hint_value
    elif isinstance(existing, dict) and isinstance(existing.get("api_key_hint"), str):
        payload["api_key_hint"] = existing["api_key_hint"]
    return payload


def normalize_capabilities(capabilities: list[str] | None) -> list[str]:
    if not capabilities:
        raise ProviderConfigError(
            "invalid_capabilities", "At least one capability (chat or embedding) is required."
        )
    normalized: list[str] = []
    for raw in capabilities:
        name = str(raw).strip().lower()
        if name not in CAPABILITY_NAMES:
            raise ProviderConfigError(
                "invalid_capabilities", f"Unsupported capability: {raw}."
            )
        if name not in normalized:
            normalized.append(name)
    if "chat" not in normalized and "embedding" not in normalized:
        raise ProviderConfigError(
            "invalid_capabilities", "Provider must support at least chat or embedding."
        )
    return normalized


def encrypt_provider_key(api_key: str, settings: Settings) -> bytes:
    if not settings.app_encryption_key:
        raise ProviderConfigError(
            "encryption_not_configured",
            "APP_ENCRYPTION_KEY must be configured before saving an API key.",
        )
    try:
        return encrypt_secret(api_key, settings.app_encryption_key)
    except Exception as exc:  # noqa: BLE001 - invalid Fernet key
        raise ProviderConfigError(
            "encryption_not_configured",
            "APP_ENCRYPTION_KEY is invalid; cannot encrypt the API key.",
        ) from exc


def resolve_provider_api_key(config: ProviderConfig, settings: Settings) -> str | None:
    if config.encrypted_api_key is None:
        return None
    try:
        return decrypt_secret(bytes(config.encrypted_api_key), settings.app_encryption_key)
    except ValueError as exc:
        raise ProviderConfigError(
            "encryption_not_configured",
            "APP_ENCRYPTION_KEY is missing or invalid; cannot decrypt the stored API key.",
        ) from exc


def build_provider_for_config(
    config: ProviderConfig,
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> LLMProvider:
    return build_llm_provider(
        config.provider,
        base_url=config.base_url or "",
        api_key=resolve_provider_api_key(config, settings),
        timeout=settings.llm_request_timeout_seconds,
        transport=transport,
    )


def list_provider_configs(session: Session, user_id: uuid.UUID) -> list[ProviderConfig]:
    return list(
        session.scalars(
            select(ProviderConfig)
            .where(ProviderConfig.user_id == user_id)
            .order_by(ProviderConfig.created_at, ProviderConfig.id)
        ).all()
    )


def get_owned_provider_config(
    session: Session, user_id: uuid.UUID, config_id: uuid.UUID
) -> ProviderConfig:
    config = session.scalar(
        select(ProviderConfig).where(
            ProviderConfig.id == config_id, ProviderConfig.user_id == user_id
        )
    )
    if config is None:
        raise ProviderConfigError("not_found", "Provider configuration not found.")
    return config


def resolve_chat_config(session: Session, user_id: uuid.UUID) -> ProviderConfig | None:
    configs = [
        config
        for config in list_provider_configs(session, user_id)
        if capability_flags(config)["chat"]
    ]
    if not configs:
        return None
    default = next((config for config in configs if config.is_default), None)
    return default or configs[0]


def resolve_embedding_config(session: Session, user_id: uuid.UUID) -> ProviderConfig | None:
    configs = [
        config
        for config in list_provider_configs(session, user_id)
        if capability_flags(config)["embedding"]
    ]
    if not configs:
        return None
    default = next((config for config in configs if config.is_default_embedding), None)
    return default or configs[0]


def create_provider_config(
    session: Session, user_id: uuid.UUID, data: Any, settings: Settings
) -> ProviderConfig:
    if data.provider not in SUPPORTED_PROVIDERS:
        raise ProviderConfigError(
            "unsupported_provider",
            "Only the 'openai-compatible' provider is implemented.",
        )
    base_url = validate_provider_base_url(data.base_url)
    capabilities = normalize_capabilities(data.capabilities)
    if data.is_default and "chat" not in capabilities:
        raise ProviderConfigError(
            "invalid_capabilities", "is_default requires the chat capability."
        )
    if data.is_default_embedding and "embedding" not in capabilities:
        raise ProviderConfigError(
            "invalid_capabilities", "is_default_embedding requires the embedding capability."
        )
    if data.embedding_dimension is not None and "embedding" not in capabilities:
        raise ProviderConfigError(
            "invalid_capabilities",
            "embedding_dimension requires the embedding capability.",
        )

    encrypted: bytes | None = None
    hint: str | None = None
    if data.api_key and data.api_key.strip():
        key = data.api_key.strip()
        encrypted = encrypt_provider_key(key, settings)
        hint = mask_api_key(key)

    existing = list_provider_configs(session, user_id)
    has_chat_default = any(
        config.is_default and capability_flags(config)["chat"] for config in existing
    )
    has_embedding_default = any(
        config.is_default_embedding and capability_flags(config)["embedding"]
        for config in existing
    )

    config = ProviderConfig(
        id=uuid.uuid4(),
        user_id=user_id,
        provider=data.provider,
        display_name=data.display_name.strip(),
        base_url=base_url,
        model_name=data.model_name.strip(),
        capabilities=build_capability_payload(
            capabilities,
            embedding_dimension_value=(
                data.embedding_dimension if "embedding" in capabilities else None
            ),
            api_key_hint_value=hint,
        ),
        encrypted_api_key=encrypted,
        is_default=False,
        is_default_embedding=False,
    )

    if "chat" in capabilities and (data.is_default or not has_chat_default):
        for other in existing:
            other.is_default = False
        config.is_default = True
    if "embedding" in capabilities and (data.is_default_embedding or not has_embedding_default):
        for other in existing:
            other.is_default_embedding = False
        config.is_default_embedding = True

    session.add(config)
    session.commit()
    session.refresh(config)
    return config


def update_provider_config(
    session: Session,
    user_id: uuid.UUID,
    config_id: uuid.UUID,
    data: Any,
    settings: Settings,
) -> ProviderConfig:
    config = get_owned_provider_config(session, user_id, config_id)

    if data.provider is not None:
        if data.provider not in SUPPORTED_PROVIDERS:
            raise ProviderConfigError(
                "unsupported_provider", "Only the 'openai-compatible' provider is implemented."
            )
        config.provider = data.provider
    if data.display_name is not None:
        config.display_name = data.display_name.strip()
    if data.base_url is not None:
        config.base_url = validate_provider_base_url(data.base_url)
    if data.model_name is not None:
        config.model_name = data.model_name.strip()

    current_caps = capability_list(config)
    if data.capabilities is not None:
        current_caps = normalize_capabilities(data.capabilities)
        if data.embedding_dimension is not None and "embedding" not in current_caps:
            raise ProviderConfigError(
                "invalid_capabilities",
                "embedding_dimension requires the embedding capability.",
            )
        dim = data.embedding_dimension
        if dim is None and "embedding" in current_caps:
            dim = embedding_dimension(config)
        config.capabilities = build_capability_payload(
            current_caps,
            embedding_dimension_value=dim,
            existing=config.capabilities if isinstance(config.capabilities, dict) else None,
        )
    elif data.embedding_dimension is not None:
        if "embedding" not in current_caps:
            raise ProviderConfigError(
                "invalid_capabilities",
                "embedding_dimension requires the embedding capability.",
            )
        set_embedding_dimension(config, data.embedding_dimension)

    if data.clear_api_key:
        config.encrypted_api_key = None
        payload = dict(config.capabilities or {})
        payload.pop("api_key_hint", None)
        config.capabilities = payload
    elif data.api_key is not None and data.api_key.strip():
        key = data.api_key.strip()
        config.encrypted_api_key = encrypt_provider_key(key, settings)
        payload = dict(config.capabilities or {})
        payload["api_key_hint"] = mask_api_key(key)
        config.capabilities = payload

    flags = capability_flags(config)
    others = [
        other
        for other in list_provider_configs(session, user_id)
        if other.id != config.id
    ]

    if data.is_default is True:
        if not flags["chat"]:
            raise ProviderConfigError(
                "invalid_capabilities", "is_default requires the chat capability."
            )
        for other in others:
            other.is_default = False
        config.is_default = True
    elif data.is_default is False or not flags["chat"]:
        config.is_default = False

    if data.is_default_embedding is True:
        if not flags["embedding"]:
            raise ProviderConfigError(
                "invalid_capabilities",
                "is_default_embedding requires the embedding capability.",
            )
        for other in others:
            other.is_default_embedding = False
        config.is_default_embedding = True
    elif data.is_default_embedding is False or not flags["embedding"]:
        config.is_default_embedding = False

    if (
        flags["chat"]
        and not config.is_default
        and not any(other.is_default and capability_flags(other)["chat"] for other in others)
    ):
        config.is_default = True
    if (
        flags["embedding"]
        and not config.is_default_embedding
        and not any(
            other.is_default_embedding and capability_flags(other)["embedding"]
            for other in others
        )
    ):
        config.is_default_embedding = True

    session.commit()
    session.refresh(config)
    return config


def delete_provider_config(session: Session, user_id: uuid.UUID, config_id: uuid.UUID) -> None:
    config = get_owned_provider_config(session, user_id, config_id)
    was_chat_default = config.is_default
    was_embedding_default = config.is_default_embedding
    session.delete(config)
    session.flush()

    remaining = list_provider_configs(session, user_id)
    if was_chat_default:
        replacement = next(
            (item for item in remaining if capability_flags(item)["chat"]), None
        )
        if replacement is not None:
            replacement.is_default = True
    if was_embedding_default:
        replacement = next(
            (item for item in remaining if capability_flags(item)["embedding"]), None
        )
        if replacement is not None:
            replacement.is_default_embedding = True
    session.commit()


async def test_provider_connection(
    config: ProviderConfig,
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> dict[str, Any]:
    started = time.perf_counter()
    try:
        provider = build_provider_for_config(config, settings, transport=transport)
        result = await provider.chat(
            [{"role": "user", "content": "Reply with OK."}],
            model=config.model_name,
            temperature=0.0,
            max_tokens=5,
        )
    except ProviderConfigError as exc:
        return {
            "ok": False,
            "error_code": exc.code,
            "message": exc.message,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "model": config.model_name,
        }
    except LLMError as exc:
        return {
            "ok": False,
            "error_code": exc.code,
            "message": exc.message,
            "latency_ms": int((time.perf_counter() - started) * 1000),
            "model": config.model_name,
        }
    return {
        "ok": True,
        "error_code": None,
        "message": "Connection successful.",
        "latency_ms": int((time.perf_counter() - started) * 1000),
        "model": result.model,
    }
