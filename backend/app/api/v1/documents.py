"""Documents API: upload, library, reader data, file/image proxy, reprocess, delete."""

from __future__ import annotations

import hashlib
import logging
import uuid
from contextlib import suppress
from datetime import UTC, datetime
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.storage.base import StorageError
from app.adapters.storage.factory import get_storage_provider
from app.api.deps import get_current_user_id
from app.core.config import get_settings
from app.db.session import get_db
from app.models import Document, DocumentAsset, DocumentBlock, DocumentPage, Job
from app.schemas.document import (
    AssetResponse,
    BlockListResponse,
    BlockResponse,
    DocumentListResponse,
    DocumentResponse,
    DocumentUploadResponse,
    PageResponse,
)
from app.schemas.job import JobResponse
from app.schemas.structure import StructureListResponse
from app.services.chemistry.presentation import (
    build_structure_response,
    structure_rows_for_document,
)
from app.services.documents.keys import document_original_key, preview_cache_version
from app.services.retrieval.cleanup import cleanup_document_vectors
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/documents", tags=["documents"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUserId = Annotated[uuid.UUID, Depends(get_current_user_id)]

CHUNK_SIZE = 1024 * 1024
PDF_MAGIC = b"%PDF-"
ALLOWED_MIME_TYPES = frozenset({"application/pdf", "application/x-pdf"})
PARSE_TASK_NAME = "fox_medknowledge.parse_pdf"
ENQUEUE_FAILURE_MESSAGE = "Document was stored but the parsing job could not be queued."


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _sanitize_filename(filename: str | None) -> str:
    base = (filename or "").replace("\\", "/").split("/")[-1].replace("\x00", "").strip()
    if not base:
        base = "document.pdf"
    return base[:255]


def _get_owned_document(db: Session, user_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    document = db.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return document


def _enqueue_parse_job(job: Job, document: Document, db: Session) -> None:
    """Send the Celery task after the DB transaction has been committed."""
    try:
        celery_app.send_task(
            PARSE_TASK_NAME,
            args=[str(document.id), str(job.id)],
            task_id=str(job.id),
        )
    except Exception:  # noqa: BLE001 - broker may be unavailable
        logger.exception("Failed to enqueue parse job %s for document %s", job.id, document.id)
        now = _utcnow()
        job.status = "failed"
        job.stage = "failed"
        job.error_code = "enqueue_failed"
        job.error_message = ENQUEUE_FAILURE_MESSAGE
        job.finished_at = now
        document.status = "failed"
        document.error_message = ENQUEUE_FAILURE_MESSAGE
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=ENQUEUE_FAILURE_MESSAGE,
        ) from None


@router.post(
    "",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    file: Annotated[UploadFile, File()],
    db: DbSession,
    user_id: CurrentUserId,
) -> DocumentUploadResponse:
    settings = get_settings()
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only PDF uploads (application/pdf) are supported.",
        )

    filename = _sanitize_filename(file.filename)
    hasher = hashlib.sha256()
    total = 0
    header = b""
    try:
        while True:
            chunk = file.file.read(CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=(
                        "File exceeds the maximum upload size of "
                        f"{settings.max_upload_size_mb} MB."
                    ),
                )
            if len(header) < len(PDF_MAGIC):
                header += chunk[: len(PDF_MAGIC) - len(header)]
            hasher.update(chunk)

        if total == 0:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Uploaded file is empty."
            )
        if not header.startswith(PDF_MAGIC):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="File is not a valid PDF (missing %PDF- header).",
            )
        file.file.seek(0)
        data = file.file.read()
    finally:
        file.file.close()

    document_id = uuid.uuid4()
    job_id = uuid.uuid4()
    storage_key = document_original_key(user_id, document_id)
    storage = get_storage_provider()
    try:
        storage.put_bytes(storage_key, data, "application/pdf")
    except Exception:  # noqa: BLE001
        logger.exception("Failed to store uploaded PDF for document %s", document_id)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to store the uploaded file. Please try again later.",
        ) from None

    document = Document(
        id=document_id,
        user_id=user_id,
        filename=filename,
        mime_type="application/pdf",
        file_size=total,
        sha256=hasher.hexdigest(),
        storage_key=storage_key,
        language="unknown",
        page_count=0,
        status="queued",
    )
    job = Job(
        id=job_id,
        user_id=user_id,
        document_id=document_id,
        job_type="parse_pdf",
        status="queued",
        progress=0,
        stage="queued",
        attempts=0,
    )
    db.add_all([document, job])
    try:
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        with suppress(Exception):
            storage.delete(storage_key)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to record the uploaded document.",
        ) from None

    # Commit first, then enqueue so the worker can always find document + job rows.
    _enqueue_parse_job(job, document, db)
    return DocumentUploadResponse(document_id=document.id, status=document.status, job_id=job.id)


@router.get("", response_model=DocumentListResponse)
def list_documents(
    db: DbSession,
    user_id: CurrentUserId,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
) -> DocumentListResponse:
    base = select(Document).where(Document.user_id == user_id)
    if status_filter:
        base = base.where(Document.status == status_filter)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    items = db.scalars(
        base.order_by(Document.created_at.desc(), Document.id.desc()).offset(offset).limit(limit)
    ).all()
    return DocumentListResponse(
        items=[DocumentResponse.model_validate(item) for item in items],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
) -> DocumentResponse:
    document = _get_owned_document(db, user_id, document_id)
    return DocumentResponse.model_validate(document)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
) -> Response:
    document = _get_owned_document(db, user_id, document_id)

    storage_keys = {document.storage_key}
    for page in document.pages:
        if page.rendered_image_key:
            storage_keys.add(page.rendered_image_key)
    for asset in document.assets:
        if asset.storage_key:
            storage_keys.add(asset.storage_key)

    db.delete(document)
    db.commit()

    storage = get_storage_provider()
    for key in storage_keys:
        try:
            storage.delete(key)
        except Exception:  # noqa: BLE001 - DB rows are already gone; log orphan
            logger.warning(
                "Failed to delete storage object while deleting document %s", document_id
            )
    try:
        cleanup_document_vectors(
            user_id=user_id,
            document_id=document_id,
            collection_prefix=get_settings().qdrant_collection_prefix,
        )
    except Exception:  # noqa: BLE001 - best-effort vector cleanup after DB delete
        logger.warning(
            "Failed to delete vector points while deleting document %s", document_id
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{document_id}/pages/{page_number}", response_model=PageResponse)
def get_document_page(
    document_id: uuid.UUID,
    page_number: int,
    db: DbSession,
    user_id: CurrentUserId,
) -> PageResponse:
    document = _get_owned_document(db, user_id, document_id)
    page = db.scalar(
        select(DocumentPage).where(
            DocumentPage.document_id == document.id,
            DocumentPage.page_number == page_number,
        )
    )
    if page is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page not found.")
    return PageResponse(
        id=page.id,
        document_id=page.document_id,
        page_number=page.page_number,
        width=page.width,
        height=page.height,
        text_content=page.text_content,
        parse_metadata=page.parse_metadata,
        image_url=(
            f"/api/v1/documents/{document.id}/pages/{page.page_number}/image"
            f"?v={preview_cache_version(page.rendered_image_key)}"
            if page.rendered_image_key
            else None
        ),
    )


@router.get("/{document_id}/pages/{page_number}/image")
def get_document_page_image(
    document_id: uuid.UUID,
    page_number: int,
    db: DbSession,
    user_id: CurrentUserId,
) -> Response:
    document = _get_owned_document(db, user_id, document_id)
    page = db.scalar(
        select(DocumentPage).where(
            DocumentPage.document_id == document.id,
            DocumentPage.page_number == page_number,
        )
    )
    if page is None or not page.rendered_image_key:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Page image not found.")
    try:
        data = get_storage_provider().get_bytes(page.rendered_image_key)
    except StorageError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Page image not found."
        ) from None
    return Response(
        content=data,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.get("/{document_id}/blocks", response_model=BlockListResponse)
def list_document_blocks(
    document_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
    page: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BlockListResponse:
    document = _get_owned_document(db, user_id, document_id)
    stmt = (
        select(DocumentBlock, DocumentPage.page_number)
        .join(DocumentPage, DocumentBlock.page_id == DocumentPage.id)
        .where(DocumentBlock.document_id == document.id)
    )
    if page is not None:
        stmt = stmt.where(DocumentPage.page_number == page)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.execute(
        stmt.order_by(DocumentPage.page_number, DocumentBlock.block_index)
        .offset(offset)
        .limit(limit)
    ).all()
    items = [
        BlockResponse(
            id=block.id,
            document_id=block.document_id,
            page_id=block.page_id,
            page_number=page_number,
            block_index=block.block_index,
            block_type=block.block_type,
            text_content=block.text_content,
            bbox=block.bbox,
            section_path=block.section_path,
            language=block.language,
            metadata=block.block_metadata,
            created_at=block.created_at,
        )
        for block, page_number in rows
    ]
    return BlockListResponse(items=items, total=total, limit=limit, offset=offset)


@router.get("/{document_id}/assets", response_model=list[AssetResponse])
def list_document_assets(
    document_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
) -> list[AssetResponse]:
    document = _get_owned_document(db, user_id, document_id)
    assets = db.scalars(
        select(DocumentAsset)
        .where(DocumentAsset.document_id == document.id)
        .order_by(DocumentAsset.created_at, DocumentAsset.id)
    ).all()
    return [
        AssetResponse(
            id=asset.id,
            document_id=asset.document_id,
            page_id=asset.page_id,
            asset_type=asset.asset_type,
            bbox=asset.bbox,
            caption=asset.caption,
            source_block_id=asset.source_block_id,
            created_at=asset.created_at,
            image_url=f"/api/v1/documents/{document.id}/assets/{asset.id}/image",
        )
        for asset in assets
    ]


@router.get("/{document_id}/assets/{asset_id}/image")
def get_document_asset_image(
    document_id: uuid.UUID,
    asset_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
) -> Response:
    document = _get_owned_document(db, user_id, document_id)
    asset = db.scalar(
        select(DocumentAsset).where(
            DocumentAsset.id == asset_id,
            DocumentAsset.document_id == document.id,
        )
    )
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Asset not found.")
    try:
        data = get_storage_provider().get_bytes(asset.storage_key)
    except StorageError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Asset image not found."
        ) from None
    return Response(
        content=data,
        media_type="image/png",
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/{document_id}/structures", response_model=StructureListResponse)
def list_document_structures(
    document_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
) -> StructureListResponse:
    document = _get_owned_document(db, user_id, document_id)
    rows = structure_rows_for_document(db, document.id)
    items = [
        build_structure_response(structure, asset, page_number)
        for structure, asset, page_number in rows
    ]
    return StructureListResponse(items=items, total=len(items))


@router.post(
    "/{document_id}/reprocess",
    response_model=JobResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def reprocess_document(
    document_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
) -> JobResponse:
    document = _get_owned_document(db, user_id, document_id)
    job = Job(
        id=uuid.uuid4(),
        user_id=user_id,
        document_id=document.id,
        job_type="parse_pdf",
        status="queued",
        progress=0,
        stage="queued",
        attempts=0,
    )
    document.status = "queued"
    document.error_message = None
    db.add(job)
    db.commit()
    _enqueue_parse_job(job, document, db)
    return JobResponse.model_validate(job)


def _parse_byte_range(header: str, total: int) -> tuple[int, int]:
    """Parse a single ``bytes=start-end`` Range header. Raises ValueError when invalid."""
    if not header.startswith("bytes="):
        raise ValueError("Unsupported range unit")
    spec = header[len("bytes=") :].strip()
    if not spec or "," in spec:
        raise ValueError("Unsupported multi-range request")
    start_text, sep, end_text = spec.partition("-")
    if not sep:
        raise ValueError("Malformed range")
    if start_text == "":
        if not end_text.isdigit():
            raise ValueError("Malformed suffix range")
        suffix = int(end_text)
        if suffix <= 0 or total <= 0:
            raise ValueError("Invalid suffix range")
        return max(total - suffix, 0), total - 1
    if not start_text.isdigit():
        raise ValueError("Malformed range start")
    start = int(start_text)
    if end_text == "":
        end = total - 1
    else:
        if not end_text.isdigit():
            raise ValueError("Malformed range end")
        end = int(end_text)
    if total <= 0 or start >= total or end < start:
        raise ValueError("Unsatisfiable range")
    return start, min(end, total - 1)


@router.get("/{document_id}/file")
def get_document_file(
    document_id: uuid.UUID,
    request: Request,
    db: DbSession,
    user_id: CurrentUserId,
) -> Response:
    document = _get_owned_document(db, user_id, document_id)
    try:
        data = get_storage_provider().get_bytes(document.storage_key)
    except StorageError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Stored PDF file not found."
        ) from None

    total = len(data)
    base_headers = {
        "Accept-Ranges": "bytes",
        "Content-Disposition": f'inline; filename="{document.id}.pdf"',
        "Cache-Control": "private, max-age=0, must-revalidate",
    }
    range_header = request.headers.get("range")
    if range_header:
        try:
            start, end = _parse_byte_range(range_header, total)
        except ValueError:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{total}"},
            )
        payload = data[start : end + 1]
        headers = {
            **base_headers,
            "Content-Range": f"bytes {start}-{end}/{total}",
            "Content-Length": str(len(payload)),
        }
        return Response(
            content=payload,
            status_code=status.HTTP_206_PARTIAL_CONTENT,
            media_type="application/pdf",
            headers=headers,
        )

    headers = {**base_headers, "Content-Length": str(total)}
    return Response(content=data, media_type="application/pdf", headers=headers)
