from __future__ import annotations

import pytest
from qdrant_client import QdrantClient

from app.adapters.vectorstore.base import VectorPoint
from app.adapters.vectorstore.errors import VectorStoreError
from app.adapters.vectorstore.qdrant import QdrantVectorStoreProvider
from app.services.retrieval.collections import (
    collection_name,
    model_collection_prefix,
    sanitize_model_name,
)


@pytest.fixture
def store() -> QdrantVectorStoreProvider:
    provider = QdrantVectorStoreProvider(client=QdrantClient(":memory:"))
    try:
        yield provider
    finally:
        provider.close()


def _point(point_id: str, vector: list[float], **payload) -> VectorPoint:
    return VectorPoint(id=point_id, vector=vector, payload=payload)


def test_ensure_collection_creates_once_and_validates_dimension(store):
    store.ensure_collection("chunks", 4)
    store.ensure_collection("chunks", 4)
    assert store.list_collections() == ["chunks"]

    with pytest.raises(VectorStoreError) as excinfo:
        store.ensure_collection("chunks", 3)
    assert excinfo.value.code == "embedding_dimension_mismatch"

    store.delete_collection("chunks")
    assert store.list_collections() == []
    # Deleting a missing collection is a no-op.
    store.delete_collection("chunks")


def test_upsert_search_and_filters_isolate_users_and_pages(store):
    store.ensure_collection("chunks", 4)
    store.upsert(
        "chunks",
        [
            _point(
                "11111111-1111-1111-1111-111111111111",
                [1.0, 0.0, 0.0, 0.0],
                user_id="user-1",
                document_id="doc-1",
                page_number=1,
                text="alpha page one",
            ),
            _point(
                "22222222-2222-2222-2222-222222222222",
                [0.9, 0.1, 0.0, 0.0],
                user_id="user-1",
                document_id="doc-1",
                page_number=2,
                text="alpha page two",
            ),
            _point(
                "33333333-3333-3333-3333-333333333333",
                [1.0, 0.0, 0.0, 0.0],
                user_id="user-2",
                document_id="doc-2",
                page_number=1,
                text="other user",
            ),
        ],
    )

    all_user1 = store.search(
        "chunks", [1.0, 0.0, 0.0, 0.0], limit=10, filters={"user_id": "user-1"}
    )
    assert {hit["payload"]["text"] for hit in all_user1} == {"alpha page one", "alpha page two"}
    assert all(hit["payload"]["user_id"] == "user-1" for hit in all_user1)
    assert all(hit["score"] > 0 for hit in all_user1)

    page_two = store.search(
        "chunks",
        [1.0, 0.0, 0.0, 0.0],
        limit=10,
        filters={"user_id": "user-1", "document_id": "doc-1", "page_numbers": [2]},
    )
    assert [hit["payload"]["text"] for hit in page_two] == ["alpha page two"]

    other = store.search("chunks", [1.0, 0.0, 0.0, 0.0], limit=10, filters={"user_id": "user-2"})
    assert [hit["payload"]["text"] for hit in other] == ["other user"]

    # Unfiltered search returns everything (caller must always pass user_id).
    assert len(store.search("chunks", [1.0, 0.0, 0.0, 0.0], limit=10)) == 3
    # Missing collection yields no hits.
    assert store.search("missing", [1.0, 0.0, 0.0, 0.0]) == []


def test_delete_by_document_only_removes_that_documents_points(store):
    store.ensure_collection("chunks", 4)
    store.upsert(
        "chunks",
        [
            _point(
                "11111111-1111-1111-1111-111111111111",
                [1.0, 0, 0, 0],
                user_id="u1",
                document_id="doc-1",
            ),
            _point(
                "22222222-2222-2222-2222-222222222222",
                [1.0, 0, 0, 0],
                user_id="u1",
                document_id="doc-2",
            ),
            _point(
                "33333333-3333-3333-3333-333333333333",
                [1.0, 0, 0, 0],
                user_id="u2",
                document_id="doc-1",
            ),
        ],
    )
    store.delete_by_document("chunks", "u1", "doc-1")
    assert store.count("chunks") == 2
    assert store.count("chunks", filters={"user_id": "u1"}) == 1
    assert store.count("chunks", filters={"document_id": "doc-1"}) == 1

    # Deleting from a missing collection is a no-op.
    store.delete_by_document("missing", "u1", "doc-1")


def test_collection_naming_is_model_and_dimension_scoped():
    slug = sanitize_model_name("text-embedding-3-small")
    assert slug.startswith("text_embedding_3_small_")
    assert len(slug) == len("text_embedding_3_small_") + 8
    # Names that sanitize to the same slug must not collide.
    assert sanitize_model_name("text_embedding_3_small") != slug
    assert sanitize_model_name("BGE-M3").startswith("bge_m3_")
    assert sanitize_model_name("///").startswith("model_")
    assert (
        collection_name("fox_medknowledge", "text-embedding-3-small", 1536)
        == f"fox_medknowledge_{slug}_1536"
    )
    assert (
        collection_name("fox_medknowledge", "text-embedding-3-small", 3072)
        != collection_name("fox_medknowledge", "text-embedding-3-small", 1536)
    )
    assert model_collection_prefix("fox_medknowledge", "BGE-M3") == (
        f"fox_medknowledge_{sanitize_model_name('BGE-M3')}_"
    )
    long_name = "a-very-long-embedding-model-name-" * 4
    long_slug = sanitize_model_name(long_name)
    assert len(long_slug) <= 49
    assert long_slug.startswith("a_very_long_embedding_model_name")
    assert sanitize_model_name(long_name) != sanitize_model_name(long_name + "-v2")
