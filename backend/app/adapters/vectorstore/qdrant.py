"""Qdrant implementation of the VectorStoreProvider protocol."""

from __future__ import annotations

from typing import Any

from qdrant_client import QdrantClient
from qdrant_client.models import (
    Distance,
    FieldCondition,
    Filter,
    FilterSelector,
    MatchAny,
    MatchValue,
    PointStruct,
    VectorParams,
)

from app.adapters.vectorstore.base import VectorPoint
from app.adapters.vectorstore.errors import VectorStoreError


def _build_filter(filters: dict[str, Any] | None) -> Filter | None:
    if not filters:
        return None
    must: list[FieldCondition] = []
    for key, value in filters.items():
        if value is None:
            continue
        if key == "page_numbers":
            pages = [int(page) for page in value]
            if pages:
                must.append(
                    FieldCondition(key="page_number", match=MatchAny(any=pages))
                )
        elif isinstance(value, (list, tuple, set)):
            values = [str(item) for item in value]
            if values:
                must.append(FieldCondition(key=key, match=MatchAny(any=values)))
        else:
            must.append(FieldCondition(key=key, match=MatchValue(value=value)))
    return Filter(must=must) if must else None


class QdrantVectorStoreProvider:
    """Thin wrapper over qdrant-client supporting remote and local/embedded modes."""

    def __init__(
        self,
        *,
        client: QdrantClient | None = None,
        url: str | None = None,
        api_key: str | None = None,
        local_path: str | None = None,
        timeout: float = 30.0,
    ):
        if client is not None:
            self._client = client
        elif url and url.startswith(("http://", "https://")):
            self._client = QdrantClient(url=url, api_key=api_key or None, timeout=timeout)
        else:
            # Embedded local mode (file-backed when a path is given, in-memory otherwise).
            self._client = QdrantClient(path=local_path or ":memory:")

    @property
    def client(self) -> QdrantClient:
        return self._client

    def close(self) -> None:
        close = getattr(self._client, "close", None)
        if callable(close):
            close()

    def list_collections(self) -> list[str]:
        try:
            return [collection.name for collection in self._client.get_collections().collections]
        except Exception as exc:  # noqa: BLE001 - adapter boundary
            raise VectorStoreError(
                "vector_store_unavailable", "Unable to list vector collections."
            ) from exc

    def collection_exists(self, collection: str) -> bool:
        try:
            return bool(self._client.collection_exists(collection))
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(
                "vector_store_unavailable", "Unable to inspect the vector collection."
            ) from exc

    def ensure_collection(self, collection: str, vector_size: int) -> None:
        if vector_size <= 0:
            raise VectorStoreError("invalid_vector_size", "Vector size must be positive.")
        try:
            if self._client.collection_exists(collection):
                info = self._client.get_collection(collection)
                vectors = info.config.params.vectors
                existing_size = getattr(vectors, "size", None)
                if existing_size is None and isinstance(vectors, dict):
                    first = next(iter(vectors.values()), None)
                    existing_size = getattr(first, "size", None)
                if existing_size is not None and int(existing_size) != vector_size:
                    raise VectorStoreError(
                        "embedding_dimension_mismatch",
                        f"Collection {collection} expects vectors of size {existing_size}, "
                        f"but the embedding model returned {vector_size}.",
                    )
                return
            self._client.create_collection(
                collection_name=collection,
                vectors_config=VectorParams(size=vector_size, distance=Distance.COSINE),
            )
        except VectorStoreError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(
                "vector_store_unavailable", "Unable to create the vector collection."
            ) from exc

    def delete_collection(self, collection: str) -> None:
        try:
            if self._client.collection_exists(collection):
                self._client.delete_collection(collection)
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(
                "vector_store_unavailable", "Unable to delete the vector collection."
            ) from exc

    def upsert(self, collection: str, points: list[VectorPoint]) -> None:
        if not points:
            return
        try:
            self._client.upsert(
                collection_name=collection,
                points=[
                    PointStruct(id=point.id, vector=point.vector, payload=point.payload)
                    for point in points
                ],
                wait=True,
            )
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError("upsert_failed", "Unable to store document vectors.") from exc

    def search(
        self,
        collection: str,
        query_vector: list[float],
        *,
        limit: int = 8,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        try:
            if not self._client.collection_exists(collection):
                return []
            query_filter = _build_filter(filters)
            if hasattr(self._client, "query_points"):
                result = self._client.query_points(
                    collection_name=collection,
                    query=query_vector,
                    limit=limit,
                    query_filter=query_filter,
                    with_payload=True,
                )
                hits = result.points
            else:  # pragma: no cover - compatibility with older qdrant-client
                hits = self._client.search(
                    collection_name=collection,
                    query_vector=query_vector,
                    limit=limit,
                    query_filter=query_filter,
                    with_payload=True,
                )
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError("search_failed", "Vector search failed.") from exc
        return [
            {
                "id": str(hit.id),
                "score": float(hit.score),
                "payload": dict(hit.payload or {}),
            }
            for hit in hits
        ]

    def delete_by_document(self, collection: str, user_id: str, document_id: str) -> None:
        try:
            if not self._client.collection_exists(collection):
                return
            selector = Filter(
                must=[
                    FieldCondition(key="user_id", match=MatchValue(value=str(user_id))),
                    FieldCondition(key="document_id", match=MatchValue(value=str(document_id))),
                ]
            )
            self._client.delete(
                collection_name=collection,
                points_selector=FilterSelector(filter=selector),
                wait=True,
            )
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(
                "delete_failed", "Unable to delete document vectors."
            ) from exc

    def count(self, collection: str, filters: dict[str, Any] | None = None) -> int:
        try:
            if not self._client.collection_exists(collection):
                return 0
            result = self._client.count(
                collection_name=collection,
                count_filter=_build_filter(filters),
                exact=True,
            )
            return int(result.count)
        except Exception as exc:  # noqa: BLE001
            raise VectorStoreError(
                "vector_store_unavailable", "Unable to count vectors."
            ) from exc
