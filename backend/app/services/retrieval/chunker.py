"""Deterministic chunking of parsed document blocks for embedding.

Each chunk keeps its page number, block id, bbox, section path and parser
version so RAG citations can jump straight back to the PDF reader (ADR-0002).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Document, DocumentBlock, DocumentPage

# Fixed namespace so chunk ids are stable across re-index runs for the same block text.
CHUNK_NAMESPACE = uuid.UUID("0f6e2c9a-3a1e-5c7b-9d4a-6b8f0e2d1c3a")

MAX_CHUNK_CHARS = 1200
CHUNK_OVERLAP_CHARS = 150
_SENTENCE_SPLIT = re.compile(r"(?<=[。！？!?])\s*|(?<=\.)\s+|\n+")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    chunk_index: int
    document_id: uuid.UUID
    block_id: uuid.UUID
    page_number: int
    block_index: int
    block_type: str
    text: str
    bbox: list[float] | None
    section_path: list[str] | None
    language: str | None
    parser_version: str | None


def _join_units(units: list[str]) -> str:
    result = ""
    for unit in units:
        if not result:
            result = unit
        elif result[-1] in "。！？!?" or unit[0] in "，。！？、；：,.;:!?":
            result += unit
        else:
            result += " " + unit
    return result


def chunk_text(
    text: str,
    *,
    max_chars: int = MAX_CHUNK_CHARS,
    overlap_chars: int = CHUNK_OVERLAP_CHARS,
) -> list[str]:
    """Split long text on sentence boundaries with a small sentence overlap."""
    cleaned = " ".join((text or "").split())
    if not cleaned:
        return []
    if len(cleaned) <= max_chars:
        return [cleaned]

    units = [part.strip() for part in _SENTENCE_SPLIT.split(cleaned) if part and part.strip()]
    if not units:
        return [cleaned[i : i + max_chars] for i in range(0, len(cleaned), max_chars)]

    chunks: list[str] = []
    window: list[str] = []
    window_len = 0

    def window_size(parts: list[str]) -> int:
        if not parts:
            return 0
        return len(_join_units(parts))

    def flush() -> None:
        nonlocal window, window_len
        if not window:
            return
        chunks.append(_join_units(window))
        overlap: list[str] = []
        total = 0
        for unit in reversed(window):
            addition = len(unit) + (1 if overlap else 0)
            if total + addition > overlap_chars:
                break
            overlap.insert(0, unit)
            total += addition
        window = overlap
        window_len = window_size(window)

    for unit in units:
        if len(unit) > max_chars:
            flush()
            window = []
            window_len = 0
            start = 0
            while start < len(unit):
                end = min(len(unit), start + max_chars)
                chunks.append(unit[start:end])
                if end >= len(unit):
                    break
                start = max(end - overlap_chars, start + 1)
            continue

        if window_size(window + [unit]) <= max_chars:
            window.append(unit)
            window_len = window_size(window)
        else:
            flush()
            if window_size(window + [unit]) > max_chars:
                window = []
                window_len = 0
            window.append(unit)
            window_len = window_size(window)

    if window:
        chunks.append(_join_units(window))
    return chunks


def load_document_block_rows(
    session: Session, document_id: uuid.UUID
) -> list[tuple[DocumentBlock, int]]:
    rows = session.execute(
        select(DocumentBlock, DocumentPage.page_number)
        .join(DocumentPage, DocumentBlock.page_id == DocumentPage.id)
        .where(DocumentBlock.document_id == document_id)
        .order_by(DocumentPage.page_number, DocumentBlock.block_index)
    ).all()
    return [(block, int(page_number)) for block, page_number in rows]


def build_chunks(
    document: Document,
    block_rows: list[tuple[DocumentBlock, int]],
    *,
    max_chars: int = MAX_CHUNK_CHARS,
    overlap_chars: int = CHUNK_OVERLAP_CHARS,
) -> list[Chunk]:
    chunks: list[Chunk] = []
    chunk_index = 0
    for block, page_number in block_rows:
        text = (block.text_content or "").strip()
        if not text:
            continue
        parts = chunk_text(text, max_chars=max_chars, overlap_chars=overlap_chars)
        for part_index, part in enumerate(parts):
            chunk_id = str(
                uuid.uuid5(CHUNK_NAMESPACE, f"{document.id}:{block.id}:{part_index}")
            )
            chunks.append(
                Chunk(
                    chunk_id=chunk_id,
                    chunk_index=chunk_index,
                    document_id=document.id,
                    block_id=block.id,
                    page_number=page_number,
                    block_index=block.block_index,
                    block_type=block.block_type,
                    text=part,
                    bbox=[float(value) for value in block.bbox] if block.bbox else None,
                    section_path=list(block.section_path) if block.section_path else None,
                    language=block.language or document.language,
                    parser_version=document.parse_version,
                )
            )
            chunk_index += 1
    return chunks
