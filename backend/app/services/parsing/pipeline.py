"""Idempotent PDF parse pipeline executed by the Celery worker."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.adapters.ocsr.factory import build_ocsr_provider
from app.adapters.storage.base import StorageError, StorageProvider
from app.core.config import get_settings
from app.models import (
    ChemicalStructure,
    Document,
    DocumentAsset,
    DocumentBlock,
    DocumentPage,
    Job,
)
from app.services.chemistry.candidate_detector import classify_chemical_candidate
from app.services.chemistry.sanity import build_context_text
from app.services.chemistry.structures import (
    StructureDraft,
    apply_carried_correction,
    build_structure_draft,
    match_correction_snapshot,
    snapshot_user_corrections,
)
from app.services.documents.keys import asset_image_key, page_preview_key
from app.services.parsing.errors import PdfParseError
from app.services.parsing.pdf_parser import parse_pdf_bytes

logger = logging.getLogger(__name__)

GENERIC_FAILURE_MESSAGE = "PDF parsing failed. Please check the file and try again."


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _safe_delete(storage: StorageProvider, keys: list[str] | set[str]) -> None:
    for key in keys:
        try:
            storage.delete(key)
        except Exception:  # noqa: BLE001 - cleanup is best-effort
            logger.warning("Failed to delete storage object during cleanup.")


def _cleanup_new_keys(
    storage: StorageProvider, uploaded_keys: list[str], preexisting_keys: set[str]
) -> None:
    """Delete objects created by this parse run without touching older derived assets.

    Preview keys are immutable per parse run (``runs/{job_id}/...``), so a failed
    or cancelled run can never overwrite previews referenced by an existing ready
    document. The pre-existing check remains as a safety net for any future
    deterministic derived key.
    """
    new_keys = [key for key in uploaded_keys if key not in preexisting_keys]
    if new_keys:
        _safe_delete(storage, new_keys)


def _existing_derived_keys(session: Session, document_id: uuid.UUID) -> set[str]:
    keys: set[str] = set()
    page_keys = session.scalars(
        select(DocumentPage.rendered_image_key).where(DocumentPage.document_id == document_id)
    )
    for key in page_keys:
        if key:
            keys.add(key)
    asset_keys = session.scalars(
        select(DocumentAsset.storage_key).where(DocumentAsset.document_id == document_id)
    )
    for key in asset_keys:
        if key:
            keys.add(key)
    return keys


def _mark_failed(
    session: Session,
    *,
    job_id: uuid.UUID,
    document_id: uuid.UUID,
    code: str,
    message: str,
) -> None:
    job = session.get(Job, job_id)
    if job is not None and job.status != "cancelled":
        job.status = "failed"
        job.error_code = code
        job.error_message = message
        job.stage = "failed"
        job.finished_at = _utcnow()
    document = session.get(Document, document_id)
    if document is not None and (job is None or job.status != "cancelled"):
        document.status = "failed"
        document.error_message = message
    session.commit()


def run_parse_pdf(
    session: Session,
    storage: StorageProvider,
    *,
    document_id: uuid.UUID,
    job_id: uuid.UUID,
) -> str:
    """Parse a stored PDF and replace derived rows/assets atomically.

    Returns ``"succeeded"``, ``"failed"``, ``"cancelled"`` or ``"skipped"``.
    """
    job = session.get(Job, job_id)
    if job is None:
        logger.warning("Parse job %s not found; skipping.", job_id)
        return "skipped"
    if job.job_type != "parse_pdf":
        logger.warning("Job %s is not a parse_pdf job; skipping.", job_id)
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
            document_id=document_id,
            code="document_missing",
            message="Document not found for this parsing job.",
        )
        return "failed"

    settings = get_settings()
    now = _utcnow()
    job.status = "running"
    job.stage = "loading"
    job.progress = 5
    job.attempts = (job.attempts or 0) + 1
    job.started_at = job.started_at or now
    job.error_code = None
    job.error_message = None
    job.finished_at = None
    document.status = "processing"
    document.error_message = None
    session.commit()

    uploaded_keys: list[str] = []
    preexisting_keys: set[str] = set()
    try:
        original = storage.get_bytes(document.storage_key)
        preexisting_keys = _existing_derived_keys(session, document.id)

        job.stage = "parsing"
        job.progress = 15
        session.commit()
        parsed = parse_pdf_bytes(
            original,
            max_pages=settings.max_pdf_pages,
            timeout_seconds=settings.parse_timeout_seconds,
            render_dpi=settings.parse_render_dpi,
        )

        # Store new derived objects first; DB rows are replaced only after all uploads succeed.
        run_id = job.id
        total_pages = max(len(parsed.pages), 1)
        page_keys: dict[int, str] = {}
        for index, page in enumerate(parsed.pages, start=1):
            job.stage = "rendering"
            job.progress = 15 + int(50 * (index - 1) / total_pages)
            session.commit()
            key = page_preview_key(document.user_id, document.id, page.page_number, run_id)
            storage.put_bytes(key, page.preview_png, "image/png")
            uploaded_keys.append(key)
            page_keys[page.page_number] = key

        job.stage = "extracting_assets"
        job.progress = 70
        session.commit()
        asset_records: list[tuple[uuid.UUID, int, str, list[float] | None, str | None, str]] = []
        candidates: list[
            tuple[uuid.UUID, int, bytes, object, list[float] | None, str | None, str]
        ] = []
        for page in parsed.pages:
            for asset in page.assets:
                asset_id = uuid.uuid4()
                key = asset_image_key(document.user_id, document.id, asset_id)
                storage.put_bytes(key, asset.image_png, "image/png")
                uploaded_keys.append(key)
                decision = classify_chemical_candidate(asset.image_png, asset.bbox)
                asset_type = "chemical_candidate" if decision.is_candidate else asset.asset_type
                asset_records.append(
                    (asset_id, page.page_number, asset_type, asset.bbox, asset.caption, key)
                )
                if decision.is_candidate:
                    candidates.append(
                        (
                            asset_id,
                            page.page_number,
                            asset.image_png,
                            decision,
                            asset.bbox,
                            asset.caption,
                            page.text,
                        )
                    )

        structure_drafts: list[StructureDraft] = []
        if candidates:
            job.stage = "detecting_structures"
            job.progress = 78
            session.commit()
            ocsr_provider = build_ocsr_provider(settings)
            for (
                asset_id,
                page_number,
                image_png,
                decision,
                decision_bbox,
                caption,
                page_text,
            ) in candidates:
                structure_drafts.append(
                    build_structure_draft(
                        page_number=page_number,
                        asset_id=asset_id,
                        image_png=image_png,
                        decision=decision,  # type: ignore[arg-type]
                        provider=ocsr_provider,
                        bbox=decision_bbox,
                        context_text=build_context_text(caption, page_text),
                    )
                )

        # Cancellation check right before committing derived rows.
        session.refresh(job)
        if job.status == "cancelled":
            _cleanup_new_keys(storage, uploaded_keys, preexisting_keys)
            return "cancelled"

        job.stage = "saving"
        job.progress = 85
        old_keys = _existing_derived_keys(session, document.id)
        correction_snapshots = snapshot_user_corrections(session, document.id)

        session.execute(delete(DocumentPage).where(DocumentPage.document_id == document.id))
        session.flush()

        pages_by_number: dict[int, DocumentPage] = {}
        for page in parsed.pages:
            db_page = DocumentPage(
                document_id=document.id,
                page_number=page.page_number,
                width=page.width,
                height=page.height,
                rendered_image_key=page_keys[page.page_number],
                text_content=page.text,
                parse_metadata=page.metadata,
            )
            session.add(db_page)
            pages_by_number[page.page_number] = db_page
        session.flush()

        for page in parsed.pages:
            db_page = pages_by_number[page.page_number]
            for block in page.blocks:
                session.add(
                    DocumentBlock(
                        document_id=document.id,
                        page_id=db_page.id,
                        block_index=block.block_index,
                        block_type=block.block_type,
                        text_content=block.text_content,
                        bbox=block.bbox,
                        section_path=block.section_path,
                        language=None,
                        block_metadata=block.metadata,
                    )
                )
        for asset_id, page_number, asset_type, bbox, caption, key in asset_records:
            session.add(
                DocumentAsset(
                    id=asset_id,
                    document_id=document.id,
                    page_id=pages_by_number[page_number].id,
                    asset_type=asset_type,
                    storage_key=key,
                    bbox=bbox,
                    caption=caption,
                )
            )
        session.flush()
        for draft in structure_drafts:
            db_structure = ChemicalStructure(
                id=draft.id,
                document_id=document.id,
                page_id=pages_by_number[draft.page_number].id,
                asset_id=draft.asset_id,
                ocsr_engine=draft.ocsr_engine,
                engine_version=draft.engine_version,
                raw_smiles=draft.raw_smiles,
                corrected_smiles=None,
                canonical_smiles=draft.canonical_smiles,
                isomeric_smiles=draft.isomeric_smiles,
                inchi=draft.inchi,
                inchikey=draft.inchikey,
                molecular_formula=draft.molecular_formula,
                molecular_weight=draft.molecular_weight,
                validation_status=draft.validation_status,
                validation_details=draft.validation_details,
                user_corrected=False,
            )
            snapshot = match_correction_snapshot(draft, correction_snapshots)
            if snapshot is not None:
                apply_carried_correction(db_structure, snapshot)
            session.add(db_structure)

        document.title = parsed.title or document.title
        document.language = parsed.language
        document.page_count = parsed.page_count
        document.parse_version = parsed.parser_version
        document.status = "ready"
        document.error_message = None

        job.status = "succeeded"
        job.progress = 100
        job.stage = "done"
        job.error_code = None
        job.error_message = None
        job.finished_at = _utcnow()
        session.commit()

        stale_keys = old_keys - set(uploaded_keys)
        if stale_keys:
            _safe_delete(storage, stale_keys)
        return "succeeded"

    except PdfParseError as exc:
        session.rollback()
        _cleanup_new_keys(storage, uploaded_keys, preexisting_keys)
        _mark_failed(
            session, job_id=job_id, document_id=document_id, code=exc.code, message=exc.message
        )
        return "failed"
    except StorageError:
        session.rollback()
        _cleanup_new_keys(storage, uploaded_keys, preexisting_keys)
        _mark_failed(
            session,
            job_id=job_id,
            document_id=document_id,
            code="storage_error",
            message="Failed to read or store PDF files. Please try again later.",
        )
        return "failed"
    except Exception:  # noqa: BLE001
        session.rollback()
        _cleanup_new_keys(storage, uploaded_keys, preexisting_keys)
        logger.exception("Unexpected failure while parsing document %s", document_id)
        _mark_failed(
            session,
            job_id=job_id,
            document_id=document_id,
            code="parse_failed",
            message=GENERIC_FAILURE_MESSAGE,
        )
        return "failed"
