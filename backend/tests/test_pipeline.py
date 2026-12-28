from __future__ import annotations

import hashlib
import io
import uuid

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import func, select

from app.adapters.storage.base import StorageError
from app.adapters.storage.local import LocalStorageProvider
from app.core.config import Settings
from app.models import Document, DocumentAsset, DocumentBlock, DocumentPage, Job
from app.services.documents.keys import (
    asset_image_key,
    document_original_key,
    page_preview_key,
)
from app.services.parsing.pipeline import GENERIC_FAILURE_MESSAGE, run_parse_pdf
from app.services.users import ensure_local_user
from tests.pdf_factory import build_pdf

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _seed_document(session, storage: LocalStorageProvider, pdf_bytes: bytes, filename="paper.pdf"):
    user = ensure_local_user(session)
    document_id = uuid.uuid4()
    key = document_original_key(user.id, document_id)
    storage.put_bytes(key, pdf_bytes, "application/pdf")
    document = Document(
        id=document_id,
        user_id=user.id,
        filename=filename,
        file_size=len(pdf_bytes),
        sha256=hashlib.sha256(pdf_bytes).hexdigest(),
        storage_key=key,
        status="queued",
    )
    job = Job(
        user_id=user.id,
        document_id=document_id,
        job_type="parse_pdf",
        status="queued",
        progress=0,
        stage="queued",
    )
    session.add_all([document, job])
    session.commit()
    return document, job


def _new_job(session, document: Document, user_id: uuid.UUID) -> Job:
    job = Job(
        user_id=user_id,
        document_id=document.id,
        job_type="parse_pdf",
        status="queued",
        progress=0,
        stage="queued",
    )
    document.status = "queued"
    session.add(job)
    session.commit()
    return job


def _image_pdf_bytes() -> bytes:
    image = Image.new("RGB", (120, 80), "white")
    ImageDraw.Draw(image).rectangle([10, 10, 110, 70], outline="black", width=3)
    buffer = io.BytesIO()
    image.save(buffer, format="PDF")
    return buffer.getvalue()


def test_parse_pipeline_success_populates_rows_and_storage(db_session, tmp_path):
    storage = LocalStorageProvider(tmp_path / "storage")
    pdf_bytes = build_pdf(
        title="Pipeline Paper",
        pages=[
            {"page_size": (300, 400), "text": "Hello Fox", "x": 50, "y": 300},
            {"page_size": (300, 400), "text": "Second page", "x": 40, "y": 320},
        ],
    )
    document, job = _seed_document(db_session, storage, pdf_bytes)

    result = run_parse_pdf(
        db_session, storage, document_id=document.id, job_id=job.id
    )

    assert result == "succeeded"
    db_session.refresh(document)
    db_session.refresh(job)
    assert document.status == "ready"
    assert document.error_message is None
    assert document.page_count == 2
    assert document.title == "Pipeline Paper"
    assert document.language == "en"
    assert document.parse_version.startswith("pdfplumber-")
    assert job.status == "succeeded"
    assert job.progress == 100
    assert job.stage == "done"
    assert job.attempts == 1
    assert job.error_code is None
    assert job.finished_at is not None

    pages = db_session.scalars(
        select(DocumentPage).where(DocumentPage.document_id == document.id)
    ).all()
    assert len(pages) == 2
    assert {page.page_number for page in pages} == {1, 2}
    for page in pages:
        assert page.width == 300.0 and page.height == 400.0
        assert page.rendered_image_key == page_preview_key(
            document.user_id, document.id, page.page_number, job.id
        )
        assert storage.exists(page.rendered_image_key)
        assert storage.get_bytes(page.rendered_image_key).startswith(PNG_MAGIC)

    blocks = db_session.scalars(
        select(DocumentBlock).where(DocumentBlock.document_id == document.id)
    ).all()
    assert len(blocks) == 2
    first_block = next(block for block in blocks if block.page_id == pages[0].id)
    assert first_block.text_content == "Hello Fox"
    assert first_block.bbox == pytest.approx([50.0, 90.48, 100.68, 102.48], abs=0.05)
    assert storage.exists(document.storage_key)


def test_reparse_is_idempotent_and_cleans_stale_objects(db_session, tmp_path):
    storage = LocalStorageProvider(tmp_path / "storage")
    two_pages = build_pdf(
        pages=[{"text": "Page 1"}, {"text": "Page 2"}]
    )
    document, job = _seed_document(db_session, storage, two_pages)
    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"

    stale_preview = page_preview_key(document.user_id, document.id, 2, job.id)
    assert storage.exists(stale_preview)
    old_page_count = db_session.scalar(
        select(func.count())
        .select_from(DocumentPage)
        .where(DocumentPage.document_id == document.id)
    )
    assert old_page_count == 2

    # Replace the stored original with a single-page PDF and reprocess.
    one_page = build_pdf(pages=[{"text": "Only page"}])
    storage.put_bytes(document.storage_key, one_page, "application/pdf")
    job2 = _new_job(db_session, document, document.user_id)

    assert (
        run_parse_pdf(db_session, storage, document_id=document.id, job_id=job2.id) == "succeeded"
    )

    pages = db_session.scalars(
        select(DocumentPage).where(DocumentPage.document_id == document.id)
    ).all()
    assert len(pages) == 1
    assert pages[0].page_number == 1
    blocks = db_session.scalars(
        select(DocumentBlock).where(DocumentBlock.document_id == document.id)
    ).all()
    assert len(blocks) == 1
    assert blocks[0].text_content == "Only page"
    assert not storage.exists(stale_preview)
    assert storage.exists(page_preview_key(document.user_id, document.id, 1, job2.id))
    assert not storage.exists(page_preview_key(document.user_id, document.id, 1, job.id))


def test_parse_pipeline_handles_image_assets(db_session, tmp_path):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(db_session, storage, _image_pdf_bytes(), "figure.pdf")

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"

    assets = db_session.scalars(
        select(DocumentAsset).where(DocumentAsset.document_id == document.id)
    ).all()
    assert len(assets) == 1
    asset = assets[0]
    assert asset.asset_type == "image"
    assert asset.storage_key == asset_image_key(document.user_id, document.id, asset.id)
    assert asset.bbox == pytest.approx([0.0, 0.0, 120.0, 80.0], abs=0.05)
    assert storage.exists(asset.storage_key)
    with Image.open(io.BytesIO(storage.get_bytes(asset.storage_key))) as crop:
        assert crop.size == (180, 120)


def test_parse_pipeline_failure_marks_job_and_document_failed(db_session, tmp_path):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(db_session, storage, b"%PDF-1.4\nbroken content")

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "failed"

    db_session.refresh(document)
    db_session.refresh(job)
    assert job.status == "failed"
    assert job.error_code == "invalid_pdf"
    assert job.error_message == "The file is not a readable PDF."
    assert job.finished_at is not None
    assert document.status == "failed"
    assert document.error_message == "The file is not a readable PDF."
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(DocumentPage)
            .where(DocumentPage.document_id == document.id)
        )
        == 0
    )


def test_parse_pipeline_respects_page_limit(db_session, tmp_path, monkeypatch):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(
        db_session, storage, build_pdf(pages=[{"text": "P1"}, {"text": "P2"}])
    )
    monkeypatch.setattr(
        "app.services.parsing.pipeline.get_settings",
        lambda: Settings(max_pdf_pages=1),
    )

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "failed"

    db_session.refresh(job)
    db_session.refresh(document)
    assert job.status == "failed"
    assert job.error_code == "page_limit_exceeded"
    assert document.status == "failed"


def test_parse_pipeline_maps_unexpected_errors_to_safe_message(db_session, tmp_path, monkeypatch):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(db_session, storage, build_pdf())
    monkeypatch.setattr(
        "app.services.parsing.pipeline.parse_pdf_bytes",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("secret internal detail")),
    )

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "failed"

    db_session.refresh(job)
    db_session.refresh(document)
    assert job.status == "failed"
    assert job.error_code == "parse_failed"
    assert job.error_message == GENERIC_FAILURE_MESSAGE
    assert "secret internal detail" not in (job.error_message or "")
    assert document.error_message == GENERIC_FAILURE_MESSAGE


def test_parse_pipeline_maps_storage_errors(db_session, tmp_path, monkeypatch):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(db_session, storage, build_pdf())

    def broken_get_bytes(_key):
        raise StorageError("storage down")

    monkeypatch.setattr(storage, "get_bytes", broken_get_bytes)

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "failed"

    db_session.refresh(job)
    assert job.status == "failed"
    assert job.error_code == "storage_error"


def test_parse_pipeline_skips_cancelled_and_succeeded_jobs(db_session, tmp_path):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(db_session, storage, build_pdf())
    job.status = "cancelled"
    db_session.commit()

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "cancelled"
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(DocumentPage)
            .where(DocumentPage.document_id == document.id)
        )
        == 0
    )

    job2 = _new_job(db_session, document, document.user_id)
    assert (
        run_parse_pdf(db_session, storage, document_id=document.id, job_id=job2.id) == "succeeded"
    )
    # Duplicate delivery of an already-succeeded job must not re-parse.
    assert (
        run_parse_pdf(db_session, storage, document_id=document.id, job_id=job2.id) == "succeeded"
    )
    db_session.refresh(job2)
    assert job2.attempts == 1


def test_parse_pipeline_cancel_after_uploads_removes_new_objects(db_session, tmp_path, monkeypatch):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(
        db_session, storage, build_pdf(pages=[{"text": "P1"}, {"text": "P2"}])
    )
    original_put = storage.put_bytes

    def cancel_after_first_preview(key, data, content_type):
        original_put(key, data, content_type)
        if "/pages/" in key:
            job.status = "cancelled"
            db_session.commit()

    monkeypatch.setattr(storage, "put_bytes", cancel_after_first_preview)

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "cancelled"

    assert (
        db_session.scalar(
            select(func.count())
            .select_from(DocumentPage)
            .where(DocumentPage.document_id == document.id)
        )
        == 0
    )
    assert not storage.exists(page_preview_key(document.user_id, document.id, 1, job.id))
    assert not storage.exists(page_preview_key(document.user_id, document.id, 2, job.id))


def test_parse_pipeline_failure_after_uploads_removes_new_objects(
    db_session, tmp_path, monkeypatch
):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(
        db_session, storage, build_pdf(pages=[{"text": "P1"}, {"text": "P2"}])
    )
    original_put = storage.put_bytes
    calls = {"count": 0}

    def flaky_put(key, data, content_type):
        calls["count"] += 1
        if calls["count"] == 2:
            raise StorageError("disk full")
        original_put(key, data, content_type)

    monkeypatch.setattr(storage, "put_bytes", flaky_put)

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "failed"

    db_session.refresh(job)
    db_session.refresh(document)
    assert job.status == "failed"
    assert job.error_code == "storage_error"
    assert document.status == "failed"
    assert not storage.exists(page_preview_key(document.user_id, document.id, 1, job.id))
    assert not storage.exists(page_preview_key(document.user_id, document.id, 2, job.id))


def test_failed_reparse_keeps_existing_previews(db_session, tmp_path, monkeypatch):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(
        db_session, storage, build_pdf(pages=[{"text": "P1"}, {"text": "P2"}])
    )
    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"
    key1 = page_preview_key(document.user_id, document.id, 1, job.id)
    key2 = page_preview_key(document.user_id, document.id, 2, job.id)
    old_preview_bytes = storage.get_bytes(key1)

    job2 = _new_job(db_session, document, document.user_id)
    original_put = storage.put_bytes
    job2_page2_key = page_preview_key(document.user_id, document.id, 2, job2.id)

    def fail_on_second_preview(key, data, content_type):
        if key == job2_page2_key:
            raise StorageError("disk full")
        original_put(key, data, content_type)

    monkeypatch.setattr(storage, "put_bytes", fail_on_second_preview)

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job2.id) == "failed"

    db_session.refresh(job2)
    assert job2.status == "failed"
    assert storage.exists(key1)
    assert storage.exists(key2)
    assert storage.get_bytes(key1) == old_preview_bytes
    assert not storage.exists(page_preview_key(document.user_id, document.id, 1, job2.id))
    assert (
        db_session.scalar(
            select(func.count())
            .select_from(DocumentPage)
            .where(DocumentPage.document_id == document.id)
        )
        == 2
    )


def test_reparse_cleans_stale_asset_crops(db_session, tmp_path):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(db_session, storage, _image_pdf_bytes(), "figure.pdf")
    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"

    old_assets = db_session.scalars(
        select(DocumentAsset).where(DocumentAsset.document_id == document.id)
    ).all()
    assert len(old_assets) == 1
    old_asset_key = old_assets[0].storage_key
    old_preview_key = page_preview_key(document.user_id, document.id, 1, job.id)
    assert storage.exists(old_asset_key)
    assert storage.exists(old_preview_key)

    job2 = _new_job(db_session, document, document.user_id)
    assert (
        run_parse_pdf(db_session, storage, document_id=document.id, job_id=job2.id) == "succeeded"
    )

    db_session.expire_all()
    new_assets = db_session.scalars(
        select(DocumentAsset).where(DocumentAsset.document_id == document.id)
    ).all()
    assert len(new_assets) == 1
    assert new_assets[0].storage_key != old_asset_key
    assert storage.exists(new_assets[0].storage_key)
    assert not storage.exists(old_asset_key)
    assert not storage.exists(old_preview_key)
