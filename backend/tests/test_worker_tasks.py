from __future__ import annotations

import uuid

from app.models import Document, Job
from app.services.users import ensure_local_user
from app.workers import tasks


def _seed_ready_document(session) -> Document:
    user = ensure_local_user(session)
    document = Document(
        user_id=user.id,
        filename="worker.pdf",
        file_size=10,
        sha256="a" * 64,
        storage_key=f"{user.id}/{uuid.uuid4()}/original.pdf",
        status="ready",
        page_count=1,
    )
    session.add(document)
    session.commit()
    return document


def test_parse_task_enqueues_index_job_only_after_success(db_session_factory, monkeypatch):
    session = db_session_factory()
    try:
        document = _seed_ready_document(session)
        document_id = document.id
        user_id = document.user_id
    finally:
        session.close()

    enqueued: list[uuid.UUID] = []
    monkeypatch.setattr(tasks, "get_session_factory", lambda: db_session_factory)
    monkeypatch.setattr(tasks, "get_storage_provider", lambda: object())
    monkeypatch.setattr(tasks, "run_parse_pdf", lambda *args, **kwargs: "succeeded")

    def fake_enqueue(session_obj, document_obj):
        enqueued.append(document_obj.id)
        return None

    monkeypatch.setattr(tasks, "enqueue_index_if_configured", fake_enqueue)

    assert tasks.parse_pdf(str(document_id), str(uuid.uuid4())) == "succeeded"
    assert enqueued == [document_id]

    # Duplicate delivery of an already-succeeded parse job must not enqueue again.
    session = db_session_factory()
    try:
        done_job = Job(
            id=uuid.uuid4(),
            user_id=user_id,
            document_id=document_id,
            job_type="parse_pdf",
            status="succeeded",
            progress=100,
            stage="done",
        )
        session.add(done_job)
        session.commit()
        done_job_id = done_job.id
    finally:
        session.close()
    assert tasks.parse_pdf(str(document_id), str(done_job_id)) == "succeeded"
    assert enqueued == [document_id]

    monkeypatch.setattr(tasks, "run_parse_pdf", lambda *args, **kwargs: "failed")
    assert tasks.parse_pdf(str(document_id), str(uuid.uuid4())) == "failed"
    assert enqueued == [document_id]

    # A crash inside the pipeline is swallowed and reported as failed.
    def explode(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(tasks, "run_parse_pdf", explode)
    assert tasks.parse_pdf(str(document_id), str(uuid.uuid4())) == "failed"
    assert enqueued == [document_id]
    assert user_id == document.user_id


def test_index_task_runs_pipeline_and_guards_crashes(db_session_factory, monkeypatch):
    session = db_session_factory()
    try:
        document = _seed_ready_document(session)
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
        document_id = document.id
        job_id = job.id
    finally:
        session.close()

    calls: list[tuple[uuid.UUID, uuid.UUID]] = []

    async def fake_run(session_obj, vector_store, *, document_id, job_id, **kwargs):
        calls.append((document_id, job_id))
        return "succeeded"

    monkeypatch.setattr(tasks, "get_session_factory", lambda: db_session_factory)
    monkeypatch.setattr(tasks, "get_vector_store", lambda: object())
    monkeypatch.setattr(tasks, "run_index_document", fake_run)

    assert tasks.index_document(str(document_id), str(job_id)) == "succeeded"
    assert calls == [(document_id, job_id)]

    async def explode(*args, **kwargs):
        raise RuntimeError("qdrant down")

    monkeypatch.setattr(tasks, "run_index_document", explode)
    assert tasks.index_document(str(document_id), str(job_id)) == "failed"
