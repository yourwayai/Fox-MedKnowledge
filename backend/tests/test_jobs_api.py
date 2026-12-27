from __future__ import annotations

import uuid

from app.models import Document, Job
from app.services.users import LOCAL_USER_ID, ensure_local_user


def _create_job(session_factory, *, status: str = "queued", document_status: str = "queued"):
    session = session_factory()
    try:
        user = ensure_local_user(session)
        document = Document(
            user_id=user.id,
            filename="job-test.pdf",
            file_size=10,
            sha256="d" * 64,
            storage_key=f"{user.id}/{uuid.uuid4()}/original.pdf",
            status=document_status,
        )
        session.add(document)
        session.flush()
        job = Job(
            user_id=user.id,
            document_id=document.id,
            job_type="parse_pdf",
            status=status,
            progress=0,
            stage=status,
        )
        session.add(job)
        session.commit()
        return str(job.id), str(document.id)
    finally:
        session.close()


def test_get_job_returns_status_payload(api_ctx):
    job_id, document_id = _create_job(api_ctx.session_factory)
    response = api_ctx.client.get(f"/api/v1/jobs/{job_id}")
    assert response.status_code == 200
    body = response.json()
    assert body["id"] == job_id
    assert body["document_id"] == document_id
    assert body["job_type"] == "parse_pdf"
    assert body["status"] == "queued"
    assert body["progress"] == 0


def test_get_unknown_job_returns_404(api_ctx):
    assert api_ctx.client.get(f"/api/v1/jobs/{uuid.uuid4()}").status_code == 404


def test_cancel_queued_job_updates_job_and_document(api_ctx):
    job_id, document_id = _create_job(api_ctx.session_factory, document_status="queued")

    response = api_ctx.client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "cancelled"
    assert body["stage"] == "cancelled"
    assert body["finished_at"] is not None

    # Idempotent repeat cancel.
    again = api_ctx.client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert again.status_code == 200
    assert again.json()["status"] == "cancelled"

    detail = api_ctx.client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["status"] == "failed"
    assert detail["error_message"] == "Parsing job was cancelled."


def test_cancel_running_job_marks_processing_document_failed(api_ctx):
    job_id, document_id = _create_job(
        api_ctx.session_factory, status="running", document_status="processing"
    )
    response = api_ctx.client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert api_ctx.client.get(f"/api/v1/documents/{document_id}").json()["status"] == "failed"


def test_cancel_finished_job_returns_409(api_ctx):
    for status in ("succeeded", "failed"):
        job_id, _document_id = _create_job(api_ctx.session_factory, status=status)
        response = api_ctx.client.post(f"/api/v1/jobs/{job_id}/cancel")
        assert response.status_code == 409
        assert "cannot be cancelled" in response.json()["detail"]


def test_cancel_reprocess_job_does_not_downgrade_ready_document(api_ctx):
    # A queued reprocess job attached to an already-ready document.
    job_id, document_id = _create_job(
        api_ctx.session_factory, status="queued", document_status="ready"
    )
    response = api_ctx.client.post(f"/api/v1/jobs/{job_id}/cancel")
    assert response.status_code == 200
    assert response.json()["status"] == "cancelled"
    assert api_ctx.client.get(f"/api/v1/documents/{document_id}").json()["status"] == "ready"


def test_job_belongs_to_local_user(api_ctx):
    job_id, _ = _create_job(api_ctx.session_factory)
    session = api_ctx.session_factory()
    try:
        job = session.get(Job, uuid.UUID(job_id))
        assert job.user_id == LOCAL_USER_ID
    finally:
        session.close()
