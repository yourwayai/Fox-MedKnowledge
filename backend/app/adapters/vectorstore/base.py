from dataclasses import dataclass
from typing import Any, Protocol


@dataclass
class VectorPoint:
    id: str
    vector: list[float]
    payload: dict[str, Any]


class VectorStoreProvider(Protocol):
    """Abstract interface for embedding indexing and filtered similarity search."""

    def upsert(self, collection: str, points: list[VectorPoint]) -> None: ...

    def search(
        self,
        collection: str,
        query_vector: list[float],
        *,
        limit: int = 8,
        filters: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]: ...

    def delete_by_document(self, collection: str, user_id: str, document_id: str) -> None: ...
