"""Vector store factory."""

from __future__ import annotations

from functools import lru_cache

from app.adapters.vectorstore.qdrant import QdrantVectorStoreProvider
from app.core.config import Settings, get_settings


def build_vector_store(settings: Settings) -> QdrantVectorStoreProvider:
    return QdrantVectorStoreProvider(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key or None,
        local_path=settings.qdrant_local_path,
    )


@lru_cache
def get_vector_store() -> QdrantVectorStoreProvider:
    return build_vector_store(get_settings())
