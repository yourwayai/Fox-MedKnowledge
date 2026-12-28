"""Chat / RAG API schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

AnswerLevel = Literal["beginner", "undergraduate", "graduate", "expert"]
AnswerLanguage = Literal["auto", "zh", "en"]


class ChatSessionCreate(BaseModel):
    document_id: uuid.UUID | None = None
    title: str | None = Field(default=None, max_length=200)


class ChatSessionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    document_id: uuid.UUID | None = None
    title: str
    created_at: datetime
    updated_at: datetime


class CitationResponse(BaseModel):
    index: int
    document_id: uuid.UUID
    page_number: int
    block_id: uuid.UUID | None = None
    quote: str
    bbox: list[float] | None = None
    relevance_score: float | None = None


class ChatMessageResponse(BaseModel):
    id: uuid.UUID
    role: str
    content: str
    model_provider: str | None = None
    model_name: str | None = None
    token_usage: dict | None = None
    created_at: datetime
    citations: list[CitationResponse] = Field(default_factory=list)


class ChatSessionDetailResponse(ChatSessionResponse):
    messages: list[ChatMessageResponse] = Field(default_factory=list)


class ChatQuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=4000)
    document_id: uuid.UUID | None = None
    page_scope: list[int] | None = Field(default=None, max_length=200)
    language: AnswerLanguage = "auto"
    answer_level: AnswerLevel = "undergraduate"

    @field_validator("question")
    @classmethod
    def _strip_question(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped:
            raise ValueError("question must not be blank")
        return stripped

    @field_validator("page_scope")
    @classmethod
    def _normalize_page_scope(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        pages = sorted({int(page) for page in value})
        if any(page < 1 for page in pages):
            raise ValueError("page_scope values must be >= 1")
        return pages or None


class ChatModelInfo(BaseModel):
    provider: str
    name: str


class ChatAnswerResponse(BaseModel):
    session_id: uuid.UUID
    message_id: uuid.UUID
    user_message_id: uuid.UUID
    answer: str
    citations: list[CitationResponse] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    model: ChatModelInfo
    token_usage: dict | None = None
