from __future__ import annotations

import asyncio
import uuid

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import select

from app.adapters.llm.errors import LLMError
from app.adapters.vectorstore.base import VectorPoint
from app.adapters.vectorstore.qdrant import QdrantVectorStoreProvider
from app.core.config import Settings
from app.models import (
    Document,
    DocumentBlock,
    DocumentPage,
    Job,
    ProviderConfig,
)
from app.services.retrieval.cleanup import (
    cleanup_document_vectors,
    drop_model_collections,
)
from app.services.retrieval.indexing import (
    EMBEDDING_FAILURE_MESSAGE,
    INDEX_TASK_NAME,
    enqueue_index_if_configured,
    run_index_document,
)
from app.services.users import ensure_local_user
from tests.fakes import FakeLLMProvider

PREFIX = "fox_medknowledge"
MODEL = "text-embedding-3-small"
COLLECTION = "fox_medknowledge_text_embedding_3_small_4"


@pytest.fixture
def store() -> QdrantVectorStoreProvider:
    provider = QdrantVectorStoreProvider(client=QdrantClient(":memory:"))
    try:
        yield provider
    finally:
        provider.close()


def _settings(**overrides) -> Settings:
    values = {
        "qdrant_collection_prefix": PREFIX,
        "embedding_batch_size": 2,
        "llm_request_timeout_seconds": 5.0,
    }
    values.update(overrides)
    return Settings(**values)


def _seed_document(session, *, status: str = "ready") -> Document:
    user = ensure_local_user(session)
    document = Document(
        user_id=user.id,
        filename="indexed.pdf",
        file_size=100,
        sha256="a" * 64,
        storage_key=f"{user.id}/{uuid.uuid4()}/original.pdf",
        title="Indexed Paper",
        language="en",
        page_count=2,
        status=status,
        parse_version="pdfplumber-test",
    )
    session.add(document)
    session.flush()
    pages = {}
    for page_number in (1, 2):
        page = DocumentPage(
            document_id=document.id,
            page_number=page_number,
            width=300,
            height=400,
            text_content="",
        )
        session.add(page)
        session.flush()
        pages[page_number] = page
    session.add_all(
        [
            DocumentBlock(
                document_id=document.id,
                page_id=pages[1].id,
                block_index=0,
                block_type="paragraph",
                text_content="Agonists bind receptors and trigger signaling.",
                bbox=[50.0, 60.0, 220.0, 90.0],
                section_path=["Introduction"],
            ),
            DocumentBlock(
                document_id=document.id,
                page_id=pages[1].id,
                block_index=1,
                block_type="paragraph",
                text_content="   ",
                bbox=[50.0, 100.0, 220.0, 120.0],
            ),
            DocumentBlock(
                document_id=document.id,
                page_id=pages[2].id,
                block_index=0,
                block_type="paragraph",
                text_content="Antagonists block receptor activation competitively.",
                bbox=[40.0, 70.0, 230.0, 110.0],
                section_path=["Results", "Binding"],
            ),
        ]
    )
    session.commit()
    return document


def _embedding_config(
    session, user_id: uuid.UUID, *, dimension: int | None = None
) -> ProviderConfig:
    capabilities: dict = {"chat": False, "vision": False, "embedding": True}
    if dimension is not None:
        capabilities["embedding_dimension"] = dimension
    config = ProviderConfig(
        user_id=user_id,
        provider="openai-compatible",
        display_name="Embeddings",
        base_url="https://api.example.com/v1",
        model_name=MODEL,
        capabilities=capabilities,
        is_default_embedding=True,
    )
    session.add(config)
    session.commit()
    return config


def _new_job(session, document: Document) -> Job:
    job = Job(
        user_id=document.user_id,
        document_id=document.id,
        job_type="index_document",
        status="queued",
        progress=0,
        stage="queued",
    )
    session.add(job)
    session.commit()
    return job


def _run(session, store, document, job, provider, settings=None):
    return asyncio.run(
        run_index_document(
            session,
            store,
            document_id=document.id,
            job_id=job.id,
            settings=settings or _settings(),
            provider_factory=lambda config, _settings_obj: provider,
        )
    )


def test_index_document_embeds_chunks_and_writes_required_payload(db_session, store):
    document = _seed_document(db_session)
    config = _embedding_config(db_session, document.user_id)
    job = _new_job(db_session, document)
    provider = FakeLLMProvider(dimension=4)

    result = _run(db_session, store, document, job, provider)

    assert result == "succeeded"
    db_session.refresh(job)
    db_session.refresh(config)
    assert job.status == "succeeded"
    assert job.progress == 100
    assert job.stage == "done"
    assert job.attempts == 1
    assert job.error_code is None
    assert config.capabilities["embedding_dimension"] == 4

    assert store.list_collections() == [COLLECTION]
    assert store.count(COLLECTION) == 2
    assert provider.embed_calls and provider.embed_calls[0]["model"] == MODEL
    assert sum(len(call["texts"]) for call in provider.embed_calls) == 2

    hits = store.search(
        COLLECTION,
        provider.vector_for("Agonists bind receptors and trigger signaling."),
        limit=10,
        filters={"user_id": str(document.user_id), "document_id": str(document.id)},
    )
    assert len(hits) == 2
    by_page = {hit["payload"]["page_number"]: hit["payload"] for hit in hits}
    page_one = by_page[1]
    assert page_one["user_id"] == str(document.user_id)
    assert page_one["document_id"] == str(document.id)
    assert page_one["embedding_model"] == MODEL
    assert page_one["language"] == "en"
    assert page_one["parser_version"] == "pdfplumber-test"
    assert page_one["bbox"] == [50.0, 60.0, 220.0, 90.0]
    assert page_one["section_path"] == ["Introduction"]
    assert page_one["block_type"] == "paragraph"
    assert page_one["document_title"] == "Indexed Paper"
    assert page_one["text"] == "Agonists bind receptors and trigger signaling."
    assert uuid.UUID(page_one["block_id"])
    assert uuid.UUID(page_one["chunk_id"])
    assert by_page[2]["section_path"] == ["Results", "Binding"]

    # Page filter narrows retrieval to the requested page.
    page_two_only = store.search(
        COLLECTION,
        provider.vector_for("query"),
        limit=10,
        filters={"user_id": str(document.user_id), "page_numbers": [2]},
    )
    assert [hit["payload"]["page_number"] for hit in page_two_only] == [2]


def test_reindex_is_idempotent_and_replaces_changed_chunks(db_session, store):
    document = _seed_document(db_session)
    _embedding_config(db_session, document.user_id)
    provider = FakeLLMProvider(dimension=4)

    job1 = _new_job(db_session, document)
    assert _run(db_session, store, document, job1, provider) == "succeeded"
    assert store.count(COLLECTION) == 2

    # Update one block's text and re-index: same chunk id is overwritten, no duplicates.
    block = db_session.scalar(
        select(DocumentBlock).where(
            DocumentBlock.document_id == document.id,
            DocumentBlock.text_content.like("Agonists%"),
        )
    )
    assert block is not None
    block.text_content = "Updated text about partial agonists."
    db_session.commit()

    job2 = _new_job(db_session, document)
    assert _run(db_session, store, document, job2, provider) == "succeeded"
    assert store.count(COLLECTION) == 2
    hits = store.search(
        COLLECTION,
        provider.vector_for("query"),
        limit=10,
        filters={"user_id": str(document.user_id)},
    )
    texts = {hit["payload"]["text"] for hit in hits}
    assert "Updated text about partial agonists." in texts
    assert "Agonists bind receptors and trigger signaling." not in texts


def test_cancel_before_upsert_keeps_existing_vectors(db_session, store):
    document = _seed_document(db_session)
    _embedding_config(db_session, document.user_id)
    provider = FakeLLMProvider(dimension=4)
    job1 = _new_job(db_session, document)
    assert _run(db_session, store, document, job1, provider) == "succeeded"
    before = store.count(COLLECTION)

    block = db_session.scalar(
        select(DocumentBlock).where(
            DocumentBlock.document_id == document.id,
            DocumentBlock.text_content.like("Agonists%"),
        )
    )
    assert block is not None
    block.text_content = "Changed text that must not be indexed after cancel."
    db_session.commit()
    job2 = _new_job(db_session, document)

    class CancellingProvider(FakeLLMProvider):
        async def embed(self, texts, *, model):
            target = db_session.get(Job, job2.id)
            assert target is not None
            target.status = "cancelled"
            target.stage = "cancelled"
            db_session.commit()
            return await super().embed(texts, model=model)

    result = _run(db_session, store, document, job2, CancellingProvider(dimension=4))
    assert result == "cancelled"
    db_session.refresh(job2)
    assert job2.status == "cancelled"
    assert store.count(COLLECTION) == before
    hits = store.search(
        COLLECTION,
        provider.vector_for("query"),
        limit=10,
        filters={"user_id": str(document.user_id)},
    )
    texts = {hit["payload"]["text"] for hit in hits}
    assert "Changed text that must not be indexed after cancel." not in texts


def test_embedding_failure_marks_job_failed_with_safe_message(db_session, store):
    document = _seed_document(db_session)
    config = _embedding_config(db_session, document.user_id)
    job = _new_job(db_session, document)
    provider = FakeLLMProvider(
        dimension=4,
        embed_error=LLMError("network_error", "Unable to reach the embedding endpoint."),
    )

    result = _run(db_session, store, document, job, provider)

    assert result == "failed"
    db_session.refresh(job)
    db_session.refresh(document)
    db_session.refresh(config)
    assert job.status == "failed"
    assert job.error_code == "embedding_failed"
    assert job.error_message == EMBEDDING_FAILURE_MESSAGE
    assert "Unable to reach" not in (job.error_message or "")
    assert document.status == "ready"
    assert "embedding_dimension" not in config.capabilities
    assert store.list_collections() == []


def test_dimension_mismatch_fails_job(db_session, store):
    document = _seed_document(db_session)
    _embedding_config(db_session, document.user_id, dimension=8)
    job = _new_job(db_session, document)
    provider = FakeLLMProvider(dimension=4)

    result = _run(db_session, store, document, job, provider)

    assert result == "failed"
    db_session.refresh(job)
    assert job.status == "failed"
    assert job.error_code == "embedding_dimension_mismatch"
    assert "4" in (job.error_message or "") and "8" in (job.error_message or "")
    assert store.list_collections() == []


def test_index_rejects_unready_document_and_missing_embedding_config(db_session, store):
    document = _seed_document(db_session, status="processing")
    job = _new_job(db_session, document)
    provider = FakeLLMProvider(dimension=4)
    assert _run(db_session, store, document, job, provider) == "failed"
    db_session.refresh(job)
    assert job.error_code == "document_not_ready"

    document.status = "ready"
    db_session.commit()
    job2 = _new_job(db_session, document)
    assert _run(db_session, store, document, job2, provider) == "failed"
    db_session.refresh(job2)
    assert job2.error_code == "embedding_not_configured"

    # Already-cancelled jobs are skipped without touching vectors.
    job3 = _new_job(db_session, document)
    job3.status = "cancelled"
    db_session.commit()
    assert _run(db_session, store, document, job3, provider) == "cancelled"


def test_enqueue_index_only_when_embedding_provider_configured(
    db_session, monkeypatch
):
    document = _seed_document(db_session)
    sent: list[dict] = []

    def fake_send_task(name, args=None, task_id=None, **kwargs):
        sent.append({"name": name, "args": args, "task_id": task_id})
        return None

    from app.workers.celery_app import celery_app

    monkeypatch.setattr(celery_app, "send_task", fake_send_task)

    # No embedding provider configured: skipped silently.
    assert enqueue_index_if_configured(db_session, document) is None
    assert sent == []

    _embedding_config(db_session, document.user_id)
    job = enqueue_index_if_configured(db_session, document)
    assert job is not None
    assert job.job_type == "index_document"
    assert job.status == "queued"
    assert sent == [
        {
            "name": INDEX_TASK_NAME,
            "args": [str(document.id), str(job.id)],
            "task_id": str(job.id),
        }
    ]

    # Broker failure marks the job failed and does not raise to the parse task.
    def broken_send_task(*_args, **_kwargs):
        raise RuntimeError("broker down")

    before_ids = set(
        db_session.scalars(
            select(Job.id).where(Job.job_type == "index_document")
        ).all()
    )
    monkeypatch.setattr(celery_app, "send_task", broken_send_task)
    assert enqueue_index_if_configured(db_session, document) is None
    db_session.expire_all()
    new_jobs = [
        job
        for job in db_session.scalars(
            select(Job).where(Job.job_type == "index_document")
        ).all()
        if job.id not in before_ids
    ]
    assert len(new_jobs) == 1
    assert new_jobs[0].status == "failed"
    assert new_jobs[0].error_code == "enqueue_failed"
    assert new_jobs[0].error_message


def test_cleanup_helpers_are_scoped_by_prefix_and_model(store):
    user_id = uuid.uuid4()
    document_id = uuid.uuid4()
    store.ensure_collection("fox_medknowledge_bge_m3_4", 2)
    store.ensure_collection("fox_medknowledge_bge_m3_8", 2)
    store.ensure_collection("other_collection", 2)
    collections = (
        "fox_medknowledge_bge_m3_4",
        "fox_medknowledge_bge_m3_8",
        "other_collection",
    )
    for collection in collections:
        store.upsert(
            collection,
            [
                VectorPoint(
                    id="11111111-1111-1111-1111-111111111111",
                    vector=[1.0, 0.0],
                    payload={"user_id": str(user_id), "document_id": str(document_id)},
                )
            ],
        )

    touched = cleanup_document_vectors(
        user_id=user_id,
        document_id=document_id,
        collection_prefix=PREFIX,
        vector_store=store,
    )
    assert sorted(touched) == [
        "fox_medknowledge_bge_m3_4",
        "fox_medknowledge_bge_m3_8",
    ]
    assert store.count("fox_medknowledge_bge_m3_4") == 0
    assert store.count("fox_medknowledge_bge_m3_8") == 0
    assert store.count("other_collection") == 1

    dropped = drop_model_collections(
        collection_prefix=PREFIX, model="BGE-M3", vector_store=store
    )
    assert sorted(dropped) == [
        "fox_medknowledge_bge_m3_4",
        "fox_medknowledge_bge_m3_8",
    ]
    assert store.list_collections() == ["other_collection"]
