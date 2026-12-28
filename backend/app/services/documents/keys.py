"""Object storage key conventions (user-scoped, never derived from raw filenames)."""

from __future__ import annotations

import uuid


def document_original_key(user_id: uuid.UUID, document_id: uuid.UUID) -> str:
    return f"{user_id}/{document_id}/original.pdf"


def page_preview_key(
    user_id: uuid.UUID,
    document_id: uuid.UUID,
    page_number: int,
    run_id: uuid.UUID | str,
) -> str:
    """Immutable per-parse-run preview key.

    Preview keys are versioned by the parse job id so a failed/cancelled reparse
    can never overwrite the previews referenced by the existing ready document,
    and so browsers can cache preview URLs immutably (see ``preview_cache_version``).
    """
    return f"{user_id}/{document_id}/runs/{run_id}/pages/{page_number}/preview.png"


def preview_cache_version(rendered_image_key: str | None) -> str:
    """Extract the parse-run id from a preview key for cache-busting query strings."""
    if not rendered_image_key:
        return "1"
    parts = rendered_image_key.split("/")
    if "runs" in parts:
        index = parts.index("runs")
        if index + 1 < len(parts):
            return parts[index + 1]
    return "1"


def asset_image_key(user_id: uuid.UUID, document_id: uuid.UUID, asset_id: uuid.UUID) -> str:
    return f"{user_id}/{document_id}/assets/{asset_id}.png"
