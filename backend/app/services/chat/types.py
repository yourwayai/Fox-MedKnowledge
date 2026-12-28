"""Shared dataclasses for RAG answers and citations."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import Any


@dataclass
class Evidence:
    index: int
    chunk_id: str
    document_id: uuid.UUID
    page_number: int
    block_id: uuid.UUID | None
    text: str
    bbox: list[float] | None
    section_path: list[str] | None
    score: float
    document_title: str | None = None


@dataclass
class CitationData:
    index: int
    document_id: uuid.UUID
    page_number: int
    block_id: uuid.UUID | None
    quote: str
    bbox: list[float] | None
    relevance_score: float | None

    def to_event(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "document_id": str(self.document_id),
            "page_number": self.page_number,
            "block_id": str(self.block_id) if self.block_id else None,
            "quote": self.quote,
            "bbox": self.bbox,
            "relevance_score": self.relevance_score,
        }
