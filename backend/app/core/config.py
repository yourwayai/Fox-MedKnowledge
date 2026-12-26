"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "Fox-MedKnowledge"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_version: str = "0.1.0"
    app_secret_key: str = "dev-only-change-me"
    app_encryption_key: str = ""
    app_base_url: str = "http://localhost:3000"
    cors_origins: str = "http://localhost:3000,http://localhost:5173"
    log_level: str = "INFO"

    auth_mode: Literal["local_single_user", "accounts"] = "local_single_user"
    max_upload_size_mb: int = 50
    max_pdf_pages: int = 300

    database_url: str = (
        "postgresql+psycopg://medknowledge:change-this-password@postgres:5432/medknowledge"
    )
    redis_url: str = "redis://redis:6379/0"

    qdrant_url: str = "http://qdrant:6333"
    qdrant_api_key: str = ""
    qdrant_collection_prefix: str = "fox_medknowledge"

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

    ocsr_engine: Literal["disabled", "decimer", "molscribe"] = "disabled"
    ocr_engine: Literal["disabled", "paddleocr"] = "disabled"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
