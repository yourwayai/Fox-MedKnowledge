"""Qdrant collection naming: one collection per (embedding model, dimension).

Putting model and dimension in the collection name guarantees that changing the
embedding model can never mix vectors of different spaces or dimensions, and
makes rebuilding as simple as dropping the model's collections.
"""

from __future__ import annotations

import hashlib
import re


def sanitize_model_name(model: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", (model or "").lower()).strip("_")
    if not slug:
        slug = "model"
    if len(slug) > 48:
        digest = hashlib.sha1((model or "").encode("utf-8")).hexdigest()[:8]
        slug = f"{slug[:40]}_{digest}"
    return slug


def collection_name(prefix: str, model: str, dimension: int) -> str:
    return f"{prefix}_{sanitize_model_name(model)}_{int(dimension)}"


def model_collection_prefix(prefix: str, model: str) -> str:
    return f"{prefix}_{sanitize_model_name(model)}_"
