"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_PLACEHOLDER_SECRETS = frozenset(
    {
        "",
        "dev-only-change-me",
        "replace-with-long-random-secret",
        "replace-with-fernet-key",
        "change-this-password",
        "change-this-minio-password",
    }
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Fox-MedKnowledge"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_version: str = "0.1.1"
    app_secret_key: str = "dev-only-change-me"
    app_encryption_key: str = ""
    app_base_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000,http://localhost:5173"
    log_level: str = "INFO"

    auth_mode: Literal["local_single_user", "accounts"] = "local_single_user"
    max_upload_size_mb: int = 50
    max_pdf_pages: int = 300
    parse_timeout_seconds: int = 120
    parse_render_dpi: int = 108

    database_url: str = (
        "postgresql+psycopg://medknowledge:change-this-password@postgres:5432/medknowledge"
    )
    redis_url: str = "redis://redis:6379/0"

    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""
    qdrant_collection_prefix: str = "fox_medknowledge"
    # Used when QDRANT_URL is empty (local dev/tests without a Qdrant server).
    qdrant_local_path: str = "./data/qdrant"

    # Sprint 2: LLM / RAG limits
    llm_request_timeout_seconds: float = 60.0
    embedding_batch_size: int = 32
    index_timeout_seconds: int = 180
    rag_top_k: int = 8
    rag_max_context_chars: int = 12000
    rag_history_max_messages: int = 8

    # Object storage: "s3" (MinIO/S3-compatible, default self-hosted stack) or
    # "local" (disk fallback for dev/tests without MinIO).
    storage_backend: Literal["local", "s3"] = "s3"
    storage_local_path: str = "./data/storage"

    s3_endpoint: str = "http://minio:9000"
    s3_bucket: str = "medknowledge"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"

    default_llm_provider: str = "openai-compatible"
    default_llm_base_url: str = ""
    default_llm_model: str = ""
    default_embedding_model: str = ""
    default_embedding_dimension: int | None = None

    ocsr_engine: Literal["disabled", "decimer", "molscribe", "http"] = "disabled"
    # Only used by optional OCSR extras; the core image ships neither engine.
    ocsr_model_path: str = ""
    ocsr_device: str = "cpu"
    # HTTP sidecar mode (OCSR_ENGINE=http): long-lived ocsr-decimer service.
    ocsr_sidecar_url: str = ""
    ocsr_sidecar_token: str = ""
    ocsr_sidecar_timeout_seconds: float = 30.0
    ocr_engine: Literal["disabled", "paddleocr"] = "disabled"

    @field_validator("default_embedding_dimension", mode="before")
    @classmethod
    def _empty_int_to_none(cls, value: object) -> object:
        # .env files often carry an empty placeholder (DEFAULT_EMBEDDING_DIMENSION=).
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @field_validator("ocsr_sidecar_timeout_seconds", mode="before")
    @classmethod
    def _empty_timeout_to_default(cls, value: object) -> object:
        # .env.example ships OCSR_SIDECAR_TIMEOUT_SECONDS= with an empty value.
        if isinstance(value, str) and not value.strip():
            return 30.0
        return value

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    def validate_startup_security(self) -> None:
        """Fail fast in production when placeholder or missing secrets are detected."""
        if self.app_env != "production":
            return

        problems: list[str] = []

        secret = self.app_secret_key.strip()
        if secret in _PLACEHOLDER_SECRETS or len(secret) < 32:
            problems.append(
                "APP_SECRET_KEY must be a random value of at least 32 characters "
                "(not a placeholder)"
            )

        fernet_key = self.app_encryption_key.strip()
        if fernet_key in _PLACEHOLDER_SECRETS:
            problems.append("APP_ENCRYPTION_KEY must be set to a valid Fernet key")
        else:
            try:
                Fernet(fernet_key.encode("utf-8"))
            except Exception:
                problems.append("APP_ENCRYPTION_KEY must be a valid Fernet key")

        if self.storage_backend == "s3" and (
            not self.s3_access_key.strip() or self.s3_secret_key.strip() in _PLACEHOLDER_SECRETS
        ):
            problems.append(
                "S3_ACCESS_KEY / S3_SECRET_KEY must not be empty or placeholder values "
                "when STORAGE_BACKEND=s3"
            )

        if problems:
            raise RuntimeError(
                "Refusing to start in production with insecure configuration: "
                + "; ".join(problems)
            )


@lru_cache
def get_settings() -> Settings:
    return Settings()
