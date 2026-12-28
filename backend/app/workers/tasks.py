"""Celery tasks for asynchronous PDF parsing, OCR, OCSR, and indexing jobs."""

from __future__ import annotations

import asyncio
import uuid

from celery.utils.log import get_task_logger

from app.adapters.storage.factory import get_storage_provider
from app.adapters.vectorstore.factory import get_vector_store
from app.core.config import get_settings
from app.db.session import get_session_factory
from app.models import Document, Job
from app.services.parsing.pipeline import run_parse_pdf
from app.services.retrieval.indexing import (
    enqueue_index_if_configured,
    run_index_document,
)
from app.workers.celery_app import celery_app

logger = get_task_logger(__name__)


@celery_app.task(name="fox_medknowledge.parse_pdf", bind=True)
def parse_pdf(self, document_id: str, job_id: str) -> str:
    """Parse a stored PDF. The task is idempotent and never raises to Celery."""
    session = get_session_factory()()
    try:
        job = session.get(Job, uuid.UUID(job_id))
        already_succeeded = job is not None and job.status == "succeeded"
        result = run_parse_pdf(
            session,
            get_storage_provider(),
            document_id=uuid.UUID(document_id),
            job_id=uuid.UUID(job_id),
        )
        # Duplicate delivery of an already-succeeded parse job must not re-index.
        if result == "succeeded" and not already_succeeded:
            document = session.get(Document, uuid.UUID(document_id))
            if document is not None:
                enqueue_index_if_configured(session, document)
        return result
    except Exception:  # noqa: BLE001 - last-resort guard so tasks fail cleanly
        logger.exception("parse_pdf task crashed for document %s", document_id)
        return "failed"
    finally:
        session.close()


@celery_app.task(
    name="fox_medknowledge.index_document",
    bind=True,
    soft_time_limit=get_settings().index_timeout_seconds,
)
def index_document(self, document_id: str, job_id: str) -> str:
    """Embed a parsed document into Qdrant. Idempotent and never raises to Celery."""
    session = get_session_factory()()
    try:
        return asyncio.run(
            run_index_document(
                session,
                get_vector_store(),
                document_id=uuid.UUID(document_id),
                job_id=uuid.UUID(job_id),
            )
        )
    except Exception:  # noqa: BLE001 - last-resort guard so tasks fail cleanly
        logger.exception("index_document task crashed for document %s", document_id)
        return "failed"
    finally:
        session.close()
