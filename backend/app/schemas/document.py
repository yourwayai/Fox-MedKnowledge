"""Document API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    filename: str
    mime_type: str
    file_size: int
    sha256: str
    title: str | None = None
    language: str
    page_count: int
    status: str
    parse_version: str | None = None
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime


class DocumentUploadResponse(BaseModel):
    document_id: uuid.UUID
    status: str
    job_id: uuid.UUID


class DocumentListResponse(BaseModel):
    items: list[DocumentResponse]
    total: int
    limit: int
    offset: int


class PageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID
    page_number: int
    width: float
    height: float
    text_content: str | None = None
    parse_metadata: dict[str, Any] = Field(default_factory=dict)
    image_url: str | None = None


class BlockResponse(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    page_id: uuid.UUID
    page_number: int
    block_index: int
    block_type: str
    text_content: str
    bbox: list[float] | None = None
    section_path: list[str] | None = None
    language: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class BlockListResponse(BaseModel):
    items: list[BlockResponse]
    total: int
    limit: int
    offset: int


class AssetResponse(BaseModel):
    id: uuid.UUID
    document_id: uuid.UUID
    page_id: uuid.UUID
    asset_type: str
    bbox: list[float] | None = None
    caption: str | None = None
    source_block_id: uuid.UUID | None = None
    created_at: datetime
    image_url: str | None = None
