"""Vector cleanup helpers for document deletion and embedding-model rebuilds."""

from __future__ import annotations

import uuid

from app.adapters.vectorstore.base import VectorStoreProvider
from app.adapters.vectorstore.factory import get_vector_store
from app.services.retrieval.collections import model_collection_prefix


def _prefix_filter(collection_prefix: str) -> str:
    return f"{collection_prefix}_"


def cleanup_document_vectors(
    *,
    user_id: uuid.UUID,
    document_id: uuid.UUID,
    collection_prefix: str,
    vector_store: VectorStoreProvider | None = None,
) -> list[str]:
    """Delete a document's points from every collection under our prefix."""
    store = vector_store or get_vector_store()
    prefix = _prefix_filter(collection_prefix)
    touched: list[str] = []
    for name in store.list_collections():
        if name.startswith(prefix):
            store.delete_by_document(name, str(user_id), str(document_id))
            touched.append(name)
    return touched


def drop_model_collections(
    *,
    collection_prefix: str,
    model: str,
    vector_store: VectorStoreProvider | None = None,
) -> list[str]:
    """Drop every collection created for an embedding model (all dimensions)."""
    store = vector_store or get_vector_store()
    prefix = model_collection_prefix(collection_prefix, model)
    dropped: list[str] = []
    for name in store.list_collections():
        if name.startswith(prefix):
            store.delete_collection(name)
            dropped.append(name)
    return dropped
