"""Object storage key conventions (user-scoped, never derived from raw filenames)."""

from __future__ import annotations

import uuid


def document_original_key(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
    return f"{user_id}/{document_id}/original.pdf"


def page_preview_key(user_id: uuid.UUID, document_id: uuid.UUID, page_number: int) -> str:
    return f"{user_id}/{document_id}/pages/{page_number}/preview.png"


def asset_image_key(user_id: uuid.UUID, document_id: uuid.UUID, asset_id: uuid.UUID) -> str:
    return f"{user_id}/{document_id}/assets/{asset_id}.png"
