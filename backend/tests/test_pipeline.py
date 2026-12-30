from __future__ import annotations

import hashlib
import io
import uuid

import pytest
from PIL import Image, ImageDraw
from sqlalchemy import func, select

from app.adapters.ocsr.base import OCSRResult
from app.adapters.storage.base import StorageError
from app.adapters.storage.local import LocalStorageProvider
from app.core.config import Settings
from app.models import (
    ChemicalStructure,
    Document,
    DocumentAsset,
    DocumentBlock,
    DocumentPage,
    Job,
)
from app.services.chemistry.structures import correct_structure_smiles
from app.services.documents.keys import (
    asset_image_key,
    document_original_key,
    page_preview_key,
)
from app.services.parsing import pipeline as pipeline_module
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


def _chemical_pdf_bytes() -> bytes:
    import math

    image = Image.new("RGB", (220, 170), "white")
    draw = ImageDraw.Draw(image)
    cx, cy, radius = 80, 80, 35
    points = [
        (cx + radius * math.cos(math.radians(60 * i)), cy + radius * math.sin(math.radians(60 * i)))
        for i in range(6)
    ]
    draw.line(points + [points[0]], fill="black", width=2)
    draw.line([points[0], (150, 45)], fill="black", width=2)
    draw.line([(150, 45), (185, 65)], fill="black", width=2)
    draw.line([points[2], (45, 145)], fill="black", width=2)
    draw.text((165, 35), "OH", fill="black")
    draw.text((15, 140), "N", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="PDF")
    return buffer.getvalue()


class _FakeOCSRProvider:
    name = "fake-ocsr"

    def __init__(self, *, raw_smiles="CC(=O)Oc1ccccc1C(=O)O", score=0.95, error=None):
        self.raw_smiles = raw_smiles
        self.score = score
        self.error = error
        self.calls = 0

    def is_available(self) -> bool:
        return True

    def recognize(self, image_bytes: bytes) -> OCSRResult:  # noqa: ARG002
        self.calls += 1
        if self.error is not None:
            raise self.error
        return OCSRResult(
            raw_smiles=self.raw_smiles,
            engine=self.name,
            engine_version="0.1",
            score=self.score,
        )


def test_parse_pipeline_marks_chemical_candidates_with_disabled_ocsr(db_session, tmp_path):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(db_session, storage, _chemical_pdf_bytes(), "structure.pdf")

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"

    assets = db_session.scalars(
        select(DocumentAsset).where(DocumentAsset.document_id == document.id)
    ).all()
    assert len(assets) == 1
    assert assets[0].asset_type == "chemical_candidate"

    structures = db_session.scalars(
        select(ChemicalStructure).where(ChemicalStructure.document_id == document.id)
    ).all()
    assert len(structures) == 1
    structure = structures[0]
    assert structure.asset_id == assets[0].id
    assert structure.ocsr_engine == "disabled"
    assert structure.raw_smiles is None
    assert structure.validation_status == "needs_review"
    assert structure.user_corrected is False
    details = structure.validation_details
    assert details["candidate"]["is_candidate"] is True
    assert details["candidate"]["score"] >= 0.5
    assert any("OCSR engine is disabled" in warning for warning in details["warnings"])
    assert details["revisions"] == []


def test_parse_pipeline_runs_ocsr_and_rdkit_for_candidates(db_session, tmp_path, monkeypatch):
    storage = LocalStorageProvider(tmp_path / "storage")
    provider = _FakeOCSRProvider()
    monkeypatch.setattr(pipeline_module, "build_ocsr_provider", lambda settings: provider)
    document, job = _seed_document(db_session, storage, _chemical_pdf_bytes(), "structure.pdf")

    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"
    assert provider.calls == 1

    db_session.expire_all()
    structure = db_session.scalar(
        select(ChemicalStructure).where(ChemicalStructure.document_id == document.id)
    )
    assert structure is not None
    assert structure.raw_smiles == "CC(=O)Oc1ccccc1C(=O)O"
    assert structure.canonical_smiles == "CC(=O)Oc1ccccc1C(=O)O"
    assert structure.molecular_formula == "C9H8O4"
    assert structure.inchikey == "BSYNRYMUTXBXSQ-UHFFFAOYSA-N"
    assert structure.ocsr_engine == "fake-ocsr"
    assert structure.engine_version == "0.1"
    assert structure.validation_status == "valid"
    assert structure.validation_details["rdkit"]["rdkit_version"]


def test_parse_pipeline_degrades_gracefully_when_ocsr_fails_or_is_low_confidence(
    db_session, tmp_path, monkeypatch
):
    storage = LocalStorageProvider(tmp_path / "storage")

    # A crashing optional engine must not fail PDF parsing.
    failing = _FakeOCSRProvider(error=RuntimeError("engine crashed"))
    monkeypatch.setattr(pipeline_module, "build_ocsr_provider", lambda settings: failing)
    document, job = _seed_document(db_session, storage, _chemical_pdf_bytes(), "crash.pdf")
    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"
    structure = db_session.scalar(
        select(ChemicalStructure).where(ChemicalStructure.document_id == document.id)
    )
    assert structure is not None
    assert structure.raw_smiles is None
    assert structure.validation_status == "needs_review"
    assert any(
        "failed on this image" in warning
        for warning in structure.validation_details["warnings"]
    )

    # Low-confidence OCSR output is parsed but flagged needs_review.
    low = _FakeOCSRProvider(raw_smiles="CCO", score=0.2)
    monkeypatch.setattr(pipeline_module, "build_ocsr_provider", lambda settings: low)
    document2, job2 = _seed_document(db_session, storage, _chemical_pdf_bytes(), "low.pdf")
    assert (
        run_parse_pdf(db_session, storage, document_id=document2.id, job_id=job2.id) == "succeeded"
    )
    db_session.expire_all()
    structure2 = db_session.scalar(
        select(ChemicalStructure).where(ChemicalStructure.document_id == document2.id)
    )
    assert structure2 is not None
    assert structure2.raw_smiles == "CCO"
    assert structure2.validation_status == "needs_review"
    assert any(
        "confidence is low" in warning
        for warning in structure2.validation_details["warnings"]
    )


def test_reparse_replaces_structures_and_cleans_old_candidate_objects(db_session, tmp_path):
    storage = LocalStorageProvider(tmp_path / "storage")
    document, job = _seed_document(db_session, storage, _chemical_pdf_bytes(), "structure.pdf")
    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"
    old_asset = db_session.scalar(
        select(DocumentAsset).where(DocumentAsset.document_id == document.id)
    )
    old_structure = db_session.scalar(
        select(ChemicalStructure).where(ChemicalStructure.document_id == document.id)
    )
    assert old_asset is not None and old_structure is not None
    old_asset_key = old_asset.storage_key
    old_structure_id = old_structure.id
    old_preview_key = page_preview_key(document.user_id, document.id, 1, job.id)

    job2 = _new_job(db_session, document, document.user_id)
    assert (
        run_parse_pdf(db_session, storage, document_id=document.id, job_id=job2.id) == "succeeded"
    )

    db_session.expire_all()
    structures = db_session.scalars(
        select(ChemicalStructure).where(ChemicalStructure.document_id == document.id)
    ).all()
    assets = db_session.scalars(
        select(DocumentAsset).where(DocumentAsset.document_id == document.id)
    ).all()
    assert len(structures) == 1
    assert len(assets) == 1
    assert structures[0].id != old_structure_id
    assert structures[0].asset_id == assets[0].id
    assert assets[0].asset_type == "chemical_candidate"
    assert not storage.exists(old_asset_key)
    assert not storage.exists(old_preview_key)
    assert storage.exists(assets[0].storage_key)


def test_reparse_preserves_user_corrected_smiles_by_page_and_bbox(
    db_session, tmp_path, monkeypatch
):
    storage = LocalStorageProvider(tmp_path / "storage")
    provider = _FakeOCSRProvider()
    monkeypatch.setattr(pipeline_module, "build_ocsr_provider", lambda settings: provider)
    document, job = _seed_document(db_session, storage, _chemical_pdf_bytes(), "structure.pdf")
    assert run_parse_pdf(db_session, storage, document_id=document.id, job_id=job.id) == "succeeded"

    structure = db_session.scalar(
        select(ChemicalStructure).where(ChemicalStructure.document_id == document.id)
    )
    assert structure is not None
    old_structure_id = structure.id
    assert structure.raw_smiles == "CC(=O)Oc1ccccc1C(=O)O"
    correct_structure_smiles(structure, smiles="C[C@H](N)C(=O)O", note="Fixed stereochemistry")
    db_session.commit()
    assert structure.user_corrected is True

    # Reparse with a different raw OCSR output: the manual correction must survive.
    provider.raw_smiles = "CCO"
    job2 = _new_job(db_session, document, document.user_id)
    assert (
        run_parse_pdf(db_session, storage, document_id=document.id, job_id=job2.id) == "succeeded"
    )

    db_session.expire_all()
    structures = db_session.scalars(
        select(ChemicalStructure).where(ChemicalStructure.document_id == document.id)
    ).all()
    assert len(structures) == 1
    new_structure = structures[0]
    assert new_structure.id != old_structure_id
    assert new_structure.raw_smiles == "CCO"
    assert new_structure.corrected_smiles == "C[C@H](N)C(=O)O"
    assert new_structure.canonical_smiles == "CC(N)C(=O)O"
    assert new_structure.isomeric_smiles == "C[C@H](N)C(=O)O"
    assert new_structure.molecular_formula == "C3H7NO2"
    assert new_structure.validation_status == "valid"
    assert new_structure.user_corrected is True
    revisions = new_structure.validation_details["revisions"]
    assert len(revisions) == 2
    assert revisions[0]["smiles"] == "C[C@H](N)C(=O)O"
    assert revisions[0]["note"] == "Fixed stereochemistry"
    assert revisions[0]["source"] == "user_correction"
    assert revisions[1]["source"] == "reparse_carryover"
    assert new_structure.validation_details["carryover"]["from_revisions"] == 1
