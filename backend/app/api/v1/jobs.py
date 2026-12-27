"""Jobs API: status polling and cancellation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user_id
from app.db.session import get_db
from app.models import Document, Job
from app.schemas.job import JobResponse

router = APIRouter(prefix="/jobs", tags=["jobs"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUserId = Annotated[uuid.UUID, Depends(get_current_user_id)]


def _get_owned_job(db: Session, user_id: uuid.UUID, job_id: uuid.UUID) -> Job:
    job = db.scalar(select(Job).where(Job.id == job_id, Job.user_id == user_id))
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found.")
    return job


@router.get("/{job_id}", response_model=JobResponse)
def get_job(
    job_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
) -> JobResponse:
    job = _get_owned_job(db, user_id, job_id)
    return JobResponse.model_validate(job)


@router.post("/{job_id}/cancel", response_model=JobResponse)
def cancel_job(
    job_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
) -> JobResponse:
    job = _get_owned_job(db, user_id, job_id)
    if job.status == "cancelled":
        return JobResponse.model_validate(job)
    if job.status in {"succeeded", "failed"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Job has already finished and cannot be cancelled.",
        )

    now = datetime.now(UTC)
    job.status = "cancelled"
    job.stage = "cancelled"
    job.finished_at = now
    if job.document_id is not None:
        document = db.get(Document, job.document_id)
        # Do not downgrade an already-parsed document when a reprocess is cancelled.
        if document is not None and document.status in {"queued", "processing"}:
            document.status = "failed"
            document.error_message = "Parsing job was cancelled."
    db.commit()
    # The worker checks job.status before parsing and again before committing rows,
    # so a DB-only cancellation is sufficient and avoids broker round-trips here.
    return JobResponse.model_validate(job)
