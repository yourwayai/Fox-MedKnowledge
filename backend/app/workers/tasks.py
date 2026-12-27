"""Celery tasks for asynchronous PDF parsing, OCR, OCSR, and indexing jobs."""

from __future__ import annotations

import uuid

from celery.utils.log import get_task_logger

from app.adapters.storage.factory import get_storage_provider
from app.db.session import get_session_factory
from app.services.parsing.pipeline import run_parse_pdf
from app.workers.celery_app import celery_app

logger = get_task_logger(__name__)


@celery_app.task(name="fox_medknowledge.parse_pdf", bind=True)
def parse_pdf(self, document_id: str, job_id: str) -> str:
    """Parse a stored PDF. The task is idempotent and never raises to Celery."""
    session = get_session_factory()()
    try:
        return run_parse_pdf(
            session,
            get_storage_provider(),
            document_id=uuid.UUID(document_id),
            job_id=uuid.UUID(job_id),
        )
    except Exception:  # noqa: BLE001 - last-resort guard so tasks fail cleanly
        logger.exception("parse_pdf task crashed for document %s", document_id)
        return "failed"
    finally:
        session.close()
