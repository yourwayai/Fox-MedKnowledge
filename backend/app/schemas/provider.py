"""Provider configuration API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ProviderConfigCreate(BaseModel):
    provider: str = "openai-compatible"
    display_name: str = Field(min_length=1, max_length=120)
    base_url: str = Field(min_length=1)
    model_name: str = Field(min_length=1, max_length=160)
    api_key: str | None = Field(default=None, max_length=4096)
    capabilities: list[str] = Field(default_factory=lambda: ["chat"])
    embedding_dimension: int | None = Field(default=None, ge=1, le=65536)
    is_default: bool = False
    is_default_embedding: bool = False


class ProviderConfigUpdate(BaseModel):
    provider: str | None = None
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    base_url: str | None = Field(default=None, min_length=1)
    model_name: str | None = Field(default=None, min_length=1, max_length=160)
    api_key: str | None = Field(default=None, max_length=4096)
    clear_api_key: bool = False
    capabilities: list[str] | None = None
    embedding_dimension: int | None = Field(default=None, ge=1, le=65536)
    is_default: bool | None = None
    is_default_embedding: bool | None = None


class ProviderConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    provider: str
    display_name: str
    base_url: str | None = None
    model_name: str
    capabilities: list[str]
    has_api_key: bool
    api_key_masked: str | None = None
    is_default: bool
    is_default_embedding: bool
    embedding_dimension: int | None = None
    created_at: datetime


class ProviderTestResponse(BaseModel):
    ok: bool
    message: str
    error_code: str | None = None
    latency_ms: int
    model: str | None = None


class EmbeddingRebuildResponse(BaseModel):
    documents: int
    jobs: list[uuid.UUID]
    collections_dropped: list[str]
