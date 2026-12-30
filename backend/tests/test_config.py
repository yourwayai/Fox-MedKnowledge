from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from fastapi import HTTPException

from app.api import deps
from app.core.config import Settings, get_settings
from app.services.users import LOCAL_USER_ID


def _valid_production_settings(**overrides) -> Settings:
    values = {
        "app_env": "production",
        "app_secret_key": "s" * 48,
        "app_encryption_key": Fernet.generate_key().decode("utf-8"),
        "storage_backend": "local",
    }
    values.update(overrides)
    return Settings(**values)


def test_development_defaults_are_allowed():
    Settings(app_env="development", app_secret_key="dev-only-change-me", app_encryption_key="")


def test_production_rejects_placeholder_secret_and_missing_fernet_key():
    settings = Settings(
        app_env="production",
        app_secret_key="replace-with-long-random-secret",
        app_encryption_key="",
        storage_backend="local",
    )
    with pytest.raises(RuntimeError) as excinfo:
        settings.validate_startup_security()

    message = str(excinfo.value)
    assert "APP_SECRET_KEY" in message
    assert "APP_ENCRYPTION_KEY" in message


def test_production_rejects_invalid_fernet_key():
    settings = _valid_production_settings(app_encryption_key="not-a-fernet-key")
    with pytest.raises(RuntimeError, match="APP_ENCRYPTION_KEY"):
        settings.validate_startup_security()


def test_production_accepts_valid_configuration():
    _valid_production_settings().validate_startup_security()


def test_production_local_backend_ignores_placeholder_s3_credentials():
    settings = _valid_production_settings(
        storage_backend="local",
        s3_access_key="",
        s3_secret_key="change-this-minio-password",
    )
    settings.validate_startup_security()


def test_production_s3_rejects_placeholder_storage_credentials():
    settings = _valid_production_settings(
        storage_backend="s3",
        s3_access_key="medknowledge",
        s3_secret_key="change-this-minio-password",
    )
    with pytest.raises(RuntimeError, match="S3_SECRET_KEY"):
        settings.validate_startup_security()

    _valid_production_settings(
        storage_backend="s3",
        s3_access_key="medknowledge",
        s3_secret_key="a-real-minio-secret",
    ).validate_startup_security()


def test_create_app_refuses_insecure_production(monkeypatch):
    from app import main as main_module

    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("APP_SECRET_KEY", "dev-only-change-me")
    monkeypatch.setenv("APP_ENCRYPTION_KEY", "")
    monkeypatch.setenv("STORAGE_BACKEND", "local")
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError, match="Refusing to start in production"):
            main_module.create_app()
    finally:
        get_settings.cache_clear()


def test_get_current_user_id_bootstraps_local_user(db_session):
    user_id = deps.get_current_user_id(db_session)
    assert user_id == LOCAL_USER_ID


def test_get_current_user_id_rejects_unimplemented_accounts_mode(db_session, monkeypatch):
    monkeypatch.setattr(deps, "get_settings", lambda: Settings(auth_mode="accounts"))
    with pytest.raises(HTTPException) as excinfo:
        deps.get_current_user_id(db_session)
    assert excinfo.value.status_code == 501


def test_empty_optional_embedding_dimension_env_is_treated_as_none(monkeypatch):
    monkeypatch.setenv("DEFAULT_EMBEDDING_DIMENSION", "")
    settings = Settings()
    assert settings.default_embedding_dimension is None
    assert Settings(default_embedding_dimension="").default_embedding_dimension is None
    assert Settings(default_embedding_dimension="1536").default_embedding_dimension == 1536
