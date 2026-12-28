from __future__ import annotations

import hashlib
import io
import uuid

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import func, select

from app.core.config import Settings
from app.models import Document, DocumentAsset, DocumentBlock, DocumentPage, Job, User
from app.services.parsing.pipeline import run_parse_pdf
from app.services.users import LOCAL_USER_ID
from tests.pdf_factory import build_pdf

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _image_pdf_bytes() -> bytes:
    image = Image.new("RGB", (120, 80), "white")
    ImageDraw.Draw(image).rectangle([10, 10, 110, 70], outline="black", width=3)
    buffer = io.BytesIO()
    image.save(buffer, format="PDF")
    return buffer.getvalue()


def _upload(
    client, data: bytes, filename: str = "paper.pdf", content_type: str = "application/pdf"
):
    return client.post(
        "/api/v1/documents",
        files={"file": (filename, data, content_type)},
    )


def _run_pipeline_for(api_ctx, document_id: str, job_id: str) -> None:
    session = api_ctx.session_factory()
    try:
        result = run_parse_pdf(
            session,
            api_ctx.storage,
            document_id=uuid.UUID(document_id),
            job_id=uuid.UUID(job_id),
        )
        assert result == "succeeded"
    finally:
        session.close()


def test_upload_pdf_creates_queued_document_and_job_then_enqueues(api_ctx):
    pdf_bytes = build_pdf(text="Hello Fox")
    response = _upload(api_ctx.client, pdf_bytes, "paper.pdf")

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "queued"
    document_id = uuid.UUID(body["document_id"])
    job_id = uuid.UUID(body["job_id"])

    assert len(api_ctx.sent) == 1
    sent = api_ctx.sent[0]
    assert sent["name"] == "fox_medknowledge.parse_pdf"
    assert sent["args"] == [str(document_id), str(job_id)]
    assert sent["task_id"] == str(job_id)

    expected_key = f"{LOCAL_USER_ID}/{document_id}/original.pdf"
    assert api_ctx.storage.exists(expected_key)
    assert api_ctx.storage.get_bytes(expected_key) == pdf_bytes

    session = api_ctx.session_factory()
    try:
        document = session.get(Document, document_id)
        job = session.get(Job, job_id)
        assert document is not None and job is not None
        assert document.user_id == LOCAL_USER_ID
        assert document.filename == "paper.pdf"
        assert document.mime_type == "application/pdf"
        assert document.file_size == len(pdf_bytes)
        assert document.sha256 == hashlib.sha256(pdf_bytes).hexdigest()
        assert document.storage_key == expected_key
        assert document.status == "queued"
        assert document.page_count == 0
        assert document.language == "unknown"
        assert job.document_id == document_id
        assert job.job_type == "parse_pdf"
        assert job.status == "queued"
        assert job.progress == 0
    finally:
        session.close()

    detail = api_ctx.client.get(f"/api/v1/documents/{document_id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == str(document_id)
    assert detail.json()["filename"] == "paper.pdf"

    listing = api_ctx.client.get("/api/v1/documents")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["id"] == str(document_id)


def test_upload_sanitizes_display_filename_and_ignores_client_paths(api_ctx):
    response = _upload(api_ctx.client, build_pdf(), "../../evil/../report.pdf")
    assert response.status_code == 201
    document_id = response.json()["document_id"]
    detail = api_ctx.client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["filename"] == "report.pdf"

    session = api_ctx.session_factory()
    try:
        document = session.get(Document, uuid.UUID(document_id))
        assert document.storage_key == f"{LOCAL_USER_ID}/{document_id}/original.pdf"
    finally:
        session.close()


def test_upload_rejects_wrong_mime_type(api_ctx):
    response = _upload(api_ctx.client, build_pdf(), "paper.pdf", content_type="text/plain")
    assert response.status_code == 415
    assert api_ctx.sent == []


def test_upload_rejects_missing_pdf_magic(api_ctx):
    response = _upload(api_ctx.client, b"this is not a pdf", "fake.pdf")
    assert response.status_code == 400
    assert api_ctx.sent == []


def test_upload_rejects_empty_file(api_ctx):
    response = _upload(api_ctx.client, b"", "empty.pdf")
    assert response.status_code == 400
    assert api_ctx.sent == []


def test_upload_streaming_size_limit_rejects_oversized_file(api_ctx, monkeypatch):
    monkeypatch.setattr(
        api_ctx.documents_module, "get_settings", lambda: Settings(max_upload_size_mb=1)
    )
    oversized = b"%PDF-1.4\n" + b"0" * (1024 * 1024)

    response = _upload(api_ctx.client, oversized, "big.pdf")

    assert response.status_code == 413
    assert api_ctx.sent == []
    session = api_ctx.session_factory()
    try:
        assert session.scalar(select(func.count()).select_from(Document)) == 0
        assert session.scalar(select(func.count()).select_from(Job)) == 0
    finally:
        session.close()


def test_enqueue_failure_marks_document_and_job_failed(api_ctx, monkeypatch):
    def broken_send_task(*_args, **_kwargs):
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr(api_ctx.documents_module.celery_app, "send_task", broken_send_task)

    response = _upload(api_ctx.client, build_pdf(), "paper.pdf")

    assert response.status_code == 503
    assert "could not be queued" in response.json()["detail"]

    session = api_ctx.session_factory()
    try:
        document = session.scalar(select(Document))
        job = session.scalar(select(Job))
        assert document.status == "failed"
        assert document.error_message == (
            "Document was stored but the parsing job could not be queued."
        )
        assert job.status == "failed"
        assert job.error_code == "enqueue_failed"
        assert job.finished_at is not None
    finally:
        session.close()


def test_document_file_supports_range_requests(api_ctx):
    pdf_bytes = build_pdf(text="Range me")
    response = _upload(api_ctx.client, pdf_bytes)
    document_id = response.json()["document_id"]

    full = api_ctx.client.get(f"/api/v1/documents/{document_id}/file")
    assert full.status_code == 200
    assert full.headers["content-type"].startswith("application/pdf")
    assert full.headers["accept-ranges"] == "bytes"
    assert full.headers["content-length"] == str(len(pdf_bytes))
    assert full.content == pdf_bytes

    partial = api_ctx.client.get(
        f"/api/v1/documents/{document_id}/file", headers={"Range": "bytes=0-4"}
    )
    assert partial.status_code == 206
    assert partial.content == b"%PDF-"
    assert partial.headers["content-range"] == f"bytes 0-4/{len(pdf_bytes)}"
    assert partial.headers["content-length"] == "5"

    suffix = api_ctx.client.get(
        f"/api/v1/documents/{document_id}/file", headers={"Range": "bytes=-4"}
    )
    assert suffix.status_code == 206
    assert suffix.content == pdf_bytes[-4:]
    last_start = len(pdf_bytes) - 4
    last_end = len(pdf_bytes) - 1
    assert suffix.headers["content-range"] == f"bytes {last_start}-{last_end}/{len(pdf_bytes)}"

    unsatisfiable = api_ctx.client.get(
        f"/api/v1/documents/{document_id}/file", headers={"Range": "bytes=999999-"}
    )
    assert unsatisfiable.status_code == 416
    assert unsatisfiable.headers["content-range"] == f"bytes */{len(pdf_bytes)}"

    multi = api_ctx.client.get(
        f"/api/v1/documents/{document_id}/file", headers={"Range": "bytes=0-1,3-4"}
    )
    assert multi.status_code == 416


def test_reader_endpoints_after_parse(api_ctx):
    pdf_bytes = build_pdf(
        title="Reader Paper",
        pages=[
            {"page_size": (300, 400), "text": "First page text", "x": 50, "y": 300},
            {"page_size": (300, 400), "text": "Second page text", "x": 50, "y": 300},
        ],
    )
    uploaded = _upload(api_ctx.client, pdf_bytes).json()
    document_id = uploaded["document_id"]
    _run_pipeline_for(api_ctx, document_id, uploaded["job_id"])

    detail = api_ctx.client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["status"] == "ready"
    assert detail["page_count"] == 2
    assert detail["title"] == "Reader Paper"

    page = api_ctx.client.get(f"/api/v1/documents/{document_id}/pages/1")
    assert page.status_code == 200
    page_body = page.json()
    assert page_body["width"] == 300.0
    assert page_body["height"] == 400.0
    assert "First page text" in page_body["text_content"]
    assert page_body["image_url"].startswith(
        f"/api/v1/documents/{document_id}/pages/1/image?v="
    )

    image = api_ctx.client.get(page_body["image_url"])
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(PNG_MAGIC)

    assert api_ctx.client.get(f"/api/v1/documents/{document_id}/pages/99").status_code == 404

    blocks = api_ctx.client.get(f"/api/v1/documents/{document_id}/blocks", params={"limit": 1})
    assert blocks.status_code == 200
    blocks_body = blocks.json()
    assert blocks_body["total"] == 2
    assert blocks_body["limit"] == 1
    assert len(blocks_body["items"]) == 1
    first = blocks_body["items"][0]
    assert first["page_number"] == 1
    assert first["bbox"] == pytest.approx([50.0, 90.48, 126.03, 102.48], abs=0.5)
    assert first["metadata"] == {}

    page2_blocks = api_ctx.client.get(
        f"/api/v1/documents/{document_id}/blocks", params={"page": 2}
    ).json()
    assert page2_blocks["total"] == 1
    assert page2_blocks["items"][0]["page_number"] == 2

    assets = api_ctx.client.get(f"/api/v1/documents/{document_id}/assets")
    assert assets.status_code == 200
    assert assets.json() == []


def test_assets_endpoints_serve_cropped_images(api_ctx):
    uploaded = _upload(api_ctx.client, _image_pdf_bytes(), "figure.pdf").json()
    document_id = uploaded["document_id"]
    _run_pipeline_for(api_ctx, document_id, uploaded["job_id"])

    assets_response = api_ctx.client.get(f"/api/v1/documents/{document_id}/assets")
    assert assets_response.status_code == 200
    assets = assets_response.json()
    assert len(assets) == 1
    asset = assets[0]
    assert asset["asset_type"] == "image"
    assert asset["bbox"] == pytest.approx([0.0, 0.0, 120.0, 80.0], abs=0.05)
    assert asset["image_url"] == f"/api/v1/documents/{document_id}/assets/{asset['id']}/image"

    image = api_ctx.client.get(asset["image_url"])
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(PNG_MAGIC)


def test_reprocess_creates_new_job_and_resets_status(api_ctx):
    uploaded = _upload(api_ctx.client, build_pdf()).json()
    document_id = uploaded["document_id"]
    _run_pipeline_for(api_ctx, document_id, uploaded["job_id"])

    response = api_ctx.client.post(f"/api/v1/documents/{document_id}/reprocess")
    assert response.status_code == 202
    job = response.json()
    assert job["status"] == "queued"
    assert job["job_type"] == "parse_pdf"
    assert job["document_id"] == document_id
    assert len(api_ctx.sent) == 2
    assert api_ctx.sent[1]["args"] == [document_id, job["id"]]

    detail = api_ctx.client.get(f"/api/v1/documents/{document_id}").json()
    assert detail["status"] == "queued"
    assert detail["error_message"] is None


def test_reprocess_enqueue_failure_marks_failed(api_ctx, monkeypatch):
    uploaded = _upload(api_ctx.client, build_pdf()).json()
    document_id = uploaded["document_id"]
    _run_pipeline_for(api_ctx, document_id, uploaded["job_id"])

    def broken_send_task(*_args, **_kwargs):
        raise RuntimeError("broker unavailable")

    monkeypatch.setattr(api_ctx.documents_module.celery_app, "send_task", broken_send_task)
    response = api_ctx.client.post(f"/api/v1/documents/{document_id}/reprocess")
    assert response.status_code == 503

    session = api_ctx.session_factory()
    try:
        document = session.get(Document, uuid.UUID(document_id))
        job = session.scalars(
            select(Job).where(Job.document_id == uuid.UUID(document_id), Job.status == "failed")
        ).one()
        assert document.status == "failed"
        assert job.error_code == "enqueue_failed"
    finally:
        session.close()


def test_delete_document_cleans_database_rows_and_storage_objects(api_ctx):
    uploaded = _upload(api_ctx.client, _image_pdf_bytes(), "figure.pdf").json()
    document_id = uploaded["document_id"]
    _run_pipeline_for(api_ctx, document_id, uploaded["job_id"])

    session = api_ctx.session_factory()
    try:
        document = session.get(Document, uuid.UUID(document_id))
        keys = {document.storage_key}
        for page in session.scalars(
            select(DocumentPage).where(DocumentPage.document_id == document.id)
        ):
            if page.rendered_image_key:
                keys.add(page.rendered_image_key)
        for asset in session.scalars(
            select(DocumentAsset).where(DocumentAsset.document_id == document.id)
        ):
            keys.add(asset.storage_key)
        assert len(keys) == 3
        assert all(api_ctx.storage.exists(key) for key in keys)
    finally:
        session.close()

    response = api_ctx.client.delete(f"/api/v1/documents/{document_id}")
    assert response.status_code == 204
    assert api_ctx.client.get(f"/api/v1/documents/{document_id}").status_code == 404
    assert all(not api_ctx.storage.exists(key) for key in keys)
    assert api_ctx.vector_cleanups == [
        {
            "user_id": LOCAL_USER_ID,
            "document_id": uuid.UUID(document_id),
            "collection_prefix": "fox_medknowledge",
        }
    ]

    session = api_ctx.session_factory()
    try:
        assert session.scalar(select(func.count()).select_from(Document)) == 0
        assert session.scalar(select(func.count()).select_from(DocumentPage)) == 0
        assert session.scalar(select(func.count()).select_from(DocumentBlock)) == 0
        assert session.scalar(select(func.count()).select_from(DocumentAsset)) == 0
        assert session.scalar(select(func.count()).select_from(Job)) == 0
    finally:
        session.close()


def test_user_isolation_returns_404_for_other_users_resources(api_ctx):
    other_user_id = uuid.uuid4()
    session = api_ctx.session_factory()
    try:
        session.add(User(id=other_user_id, display_name="Other User", locale="en"))
        session.flush()
        other_document = Document(
            user_id=other_user_id,
            filename="other.pdf",
            file_size=10,
            sha256="c" * 64,
            storage_key=f"{other_user_id}/{uuid.uuid4()}/original.pdf",
            status="ready",
        )
        session.add(other_document)
        session.flush()
        other_job = Job(
            user_id=other_user_id,
            document_id=other_document.id,
            job_type="parse_pdf",
            status="queued",
        )
        session.add(other_job)
        session.commit()
        other_document_id = str(other_document.id)
        other_job_id = str(other_job.id)
    finally:
        session.close()

    for method, path in [
        ("get", f"/api/v1/documents/{other_document_id}"),
        ("get", f"/api/v1/documents/{other_document_id}/file"),
        ("get", f"/api/v1/documents/{other_document_id}/blocks"),
        ("get", f"/api/v1/documents/{other_document_id}/assets"),
        ("post", f"/api/v1/documents/{other_document_id}/reprocess"),
        ("delete", f"/api/v1/documents/{other_document_id}"),
        ("get", f"/api/v1/jobs/{other_job_id}"),
        ("post", f"/api/v1/jobs/{other_job_id}/cancel"),
    ]:
        response = getattr(api_ctx.client, method)(path)
        assert response.status_code == 404, (method, path, response.status_code)
