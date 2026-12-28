"""Qdrant collection naming: one collection per (embedding model, dimension).

Putting model and dimension in the collection name guarantees that changing the
embedding model can never mix vectors of different spaces or dimensions, and
makes rebuilding as simple as dropping the model's collections. A short hash of
the raw model string prevents collisions between names that sanitize to the
same slug (e.g. ``text-embedding-3-small`` vs ``text_embedding_3_small``).
"""

from __future__ import annotations

import hashlib
import re


def sanitize_model_name(model: str) -> str:
    raw = (model or "").strip()
    slug = re.sub(r"[^a-z0-9]+", "_", raw.lower()).strip("_") or "model"
    if len(slug) > 40:
        slug = slug[:40].rstrip("_") or "model"
    digest = hashlib.sha1(raw.encode("utf-8")).hexdigest()[:8]
    return f"{slug}_{digest}"


def collection_name(prefix: str, model: str, dimension: int) -> str:
    return f"{prefix}_{sanitize_model_name(model)}_{int(dimension)}"


def model_collection_prefix(prefix: str, model: str) -> str:
    return f"{prefix}_{sanitize_model_name(model)}_"
