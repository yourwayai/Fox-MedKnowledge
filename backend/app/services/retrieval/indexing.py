"""Embedding + Qdrant indexing pipeline for parsed documents."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.llm.errors import LLMError, ProviderConfigError
from app.adapters.vectorstore.base import VectorPoint, VectorStoreProvider
from app.adapters.vectorstore.errors import VectorStoreError
from app.core.config import Settings, get_settings
from app.models import Document, Job
from app.services.providers.service import (
    build_provider_for_config,
    embedding_dimension,
    resolve_embedding_config,
    set_embedding_dimension,
)
from app.services.retrieval.chunker import (
    Chunk,
    build_chunks,
    load_document_block_rows,
)
from app.services.retrieval.collections import collection_name

logger = logging.getLogger(__name__)

INDEX_TASK_NAME = "fox_medknowledge.index_document"
GENERIC_INDEX_FAILURE_MESSAGE = (
    "Document indexing failed. Check the embedding provider configuration and try again."
)
INDEX_ENQUEUE_FAILURE_MESSAGE = "Document was parsed but the indexing job could not be queued."
EMBEDDING_FAILURE_MESSAGE = (
    "Embedding request failed. Check the embedding provider configuration."
)
VECTOR_STORE_FAILURE_MESSAGE = (
    "Failed to store document embeddings. Please try again later."
)


class IndexEnqueueError(RuntimeError):
    pass


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _mark_failed(
    session: Session, *, job_id: uuid.UUID, code: str, message: str
) -> None:
    job = session.get(Job, job_id)
    if job is not None and job.status != "cancelled":
        job.status = "failed"
        job.error_code = code
        job.error_message = message
        job.stage = "failed"
        job.finished_at = _utcnow()
    session.commit()


def chunk_payload(
    chunk: Chunk, document: Document, embedding_model: str
) -> dict[str, Any]:
    return {
        "chunk_id": chunk.chunk_id,
        "user_id": str(document.user_id),
        "document_id": str(document.id),
        "document_title": document.title or document.filename,
        "page_number": chunk.page_number,
        "block_id": str(chunk.block_id),
        "block_index": chunk.block_index,
        "block_type": chunk.block_type,
        "text": chunk.text,
        "bbox": chunk.bbox,
        "section_path": chunk.section_path,
        "language": chunk.language,
        "parser_version": chunk.parser_version,
        "embedding_model": embedding_model,
        "chunk_index": chunk.chunk_index,
    }


async def run_index_document(
    session: Session,
    vector_store: VectorStoreProvider,
    *,
    document_id: uuid.UUID,
    job_id: uuid.UUID,
    settings: Settings | None = None,
    provider_factory: Any = None,
) -> str:
    """Embed a ready document's blocks and replace its vectors idempotently.

    Returns ``"succeeded"``, ``"failed"``, ``"cancelled"`` or ``"skipped"``.
    """
    settings = settings or get_settings()
    provider_factory = provider_factory or build_provider_for_config

    job = session.get(Job, job_id)
    if job is None:
        logger.warning("Index job %s not found; skipping.", job_id)
        return "skipped"
    if job.job_type != "index_document":
        logger.warning("Job %s is not an index_document job; skipping.", job_id)
        return "skipped"
    if job.status in {"cancelled", "succeeded"}:
        return job.status
    if job.status not in {"queued", "running"}:
        return "skipped"

    document = session.get(Document, document_id)
    if document is None or job.document_id != document_id:
        _mark_failed(
            session,
            job_id=job_id,
            code="document_missing",
            message="Document not found for this indexing job.",
        )
        return "failed"
    if document.status != "ready":
        _mark_failed(
            session,
            job_id=job_id,
            code="document_not_ready",
            message="Document is not ready for indexing.",
        )
        return "failed"

    config = resolve_embedding_config(session, document.user_id)
    if config is None:
        _mark_failed(
            session,
            job_id=job_id,
            code="embedding_not_configured",
            message="No embedding provider is configured.",
        )
        return "failed"

    job.status = "running"
    job.stage = "loading"
    job.progress = 5
    job.attempts = (job.attempts or 0) + 1
    job.started_at = job.started_at or _utcnow()
    job.error_code = None
    job.error_message = None
    job.finished_at = None
    session.commit()

    try:
        rows = load_document_block_rows(session, document.id)
        chunks = build_chunks(document, rows)
        job.stage = "chunking"
        job.progress = 15
        session.commit()

        if not chunks:
            job.status = "succeeded"
            job.progress = 100
            job.stage = "done"
            job.finished_at = _utcnow()
            session.commit()
            return "succeeded"

        try:
            provider = provider_factory(config, settings)
        except ProviderConfigError as exc:
            _mark_failed(session, job_id=job_id, code=exc.code, message=exc.message)
            return "failed"

        model = config.model_name
        batch_size = max(1, settings.embedding_batch_size)
        total = len(chunks)
        vectors: list[list[float]] = []

        for start in range(0, total, batch_size):
            session.refresh(job)
            if job.status == "cancelled":
                return "cancelled"
            batch = chunks[start : start + batch_size]
            job.stage = "embedding"
            job.progress = 20 + int(50 * start / total)
            session.commit()
            try:
                batch_vectors = await provider.embed([chunk.text for chunk in batch], model=model)
            except LLMError:
                logger.warning("Embedding request failed while indexing document %s", document_id)
                _mark_failed(
                    session,
                    job_id=job_id,
                    code="embedding_failed",
                    message=EMBEDDING_FAILURE_MESSAGE,
                )
                return "failed"
            if len(batch_vectors) != len(batch):
                _mark_failed(
                    session,
                    job_id=job_id,
                    code="embedding_failed",
                    message=EMBEDDING_FAILURE_MESSAGE,
                )
                return "failed"
            vectors.extend(batch_vectors)

        dimension = len(vectors[0]) if vectors else 0
        if dimension <= 0 or any(len(vector) != dimension for vector in vectors):
            _mark_failed(
                session,
                job_id=job_id,
                code="embedding_dimension_mismatch",
                message="The embedding provider returned inconsistent vector dimensions.",
            )
            return "failed"

        expected_dimension = embedding_dimension(config)
        if expected_dimension is not None and expected_dimension != dimension:
            _mark_failed(
                session,
                job_id=job_id,
                code="embedding_dimension_mismatch",
                message=(
                    f"Embedding dimension {dimension} does not match the configured "
                    f"dimension {expected_dimension}."
                ),
            )
            return "failed"
        if expected_dimension is None:
            set_embedding_dimension(config, dimension)

        collection = collection_name(settings.qdrant_collection_prefix, model, dimension)

        # Cancellation check before replacing existing vectors.
        session.refresh(job)
        if job.status == "cancelled":
            session.commit()
            return "cancelled"

        job.stage = "indexing"
        job.progress = 80
        session.commit()

        points = [
            VectorPoint(
                id=chunk.chunk_id,
                vector=vector,
                payload=chunk_payload(chunk, document, model),
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        try:
            vector_store.ensure_collection(collection, dimension)
            vector_store.delete_by_document(
                collection, str(document.user_id), str(document.id)
            )
            for start in range(0, len(points), 64):
                vector_store.upsert(collection, points[start : start + 64])
        except VectorStoreError as exc:
            logger.warning(
                "Vector store failure while indexing document %s: %s", document_id, exc.code
            )
            _mark_failed(
                session,
                job_id=job_id,
                code=exc.code,
                message=VECTOR_STORE_FAILURE_MESSAGE,
            )
            return "failed"

        job.status = "succeeded"
        job.progress = 100
        job.stage = "done"
        job.error_code = None
        job.error_message = None
        job.finished_at = _utcnow()
        session.commit()
        return "succeeded"

    except Exception:  # noqa: BLE001 - keep job status truthful, never leak internals
        session.rollback()
        logger.exception("Unexpected failure while indexing document %s", document_id)
        _mark_failed(
            session,
            job_id=job_id,
            code="index_failed",
            message=GENERIC_INDEX_FAILURE_MESSAGE,
        )
        return "failed"


def create_and_enqueue_index_job(
    session: Session, *, document_id: uuid.UUID, user_id: uuid.UUID
) -> Job:
    """Create an index job, commit, then enqueue it on Celery."""
    job = Job(
        id=uuid.uuid4(),
        user_id=user_id,
        document_id=document_id,
        job_type="index_document",
        status="queued",
        progress=0,
        stage="queued",
        attempts=0,
    )
    session.add(job)
    session.commit()
    try:
        from app.workers.celery_app import celery_app

        celery_app.send_task(
            INDEX_TASK_NAME,
            args=[str(document_id), str(job.id)],
            task_id=str(job.id),
        )
    except Exception:  # noqa: BLE001 - broker may be unavailable
        logger.exception(
            "Failed to enqueue index job %s for document %s", job.id, document_id
        )
        job.status = "failed"
        job.stage = "failed"
        job.error_code = "enqueue_failed"
        job.error_message = INDEX_ENQUEUE_FAILURE_MESSAGE
        job.finished_at = _utcnow()
        session.commit()
        raise IndexEnqueueError(INDEX_ENQUEUE_FAILURE_MESSAGE) from None
    return job


def enqueue_index_if_configured(session: Session, document: Document) -> Job | None:
    """Queue indexing after a successful parse when an embedding provider exists."""
    if document.status != "ready":
        return None
    if resolve_embedding_config(session, document.user_id) is None:
        logger.info(
            "Skipping indexing for document %s: no embedding provider configured.",
            document.id,
        )
        return None
    try:
        return create_and_enqueue_index_job(
            session, document_id=document.id, user_id=document.user_id
        )
    except IndexEnqueueError:
        return None
