"""Settings API: encrypted provider configs, connection tests and embedding rebuild."""

from __future__ import annotations

import logging
import uuid
from typing import Annotated, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm.errors import ProviderConfigError
from app.adapters.vectorstore.errors import VectorStoreError
from app.api.deps import get_current_user_id
from app.core.config import get_settings
from app.db.session import get_db
from app.models import Document, ProviderConfig
from app.schemas.provider import (
    EmbeddingRebuildResponse,
    ProviderConfigCreate,
    ProviderConfigResponse,
    ProviderConfigUpdate,
    ProviderTestResponse,
)
from app.services.providers.service import (
    api_key_hint,
    capability_list,
    create_provider_config,
    delete_provider_config,
    embedding_dimension,
    get_owned_provider_config,
    list_provider_configs,
    resolve_embedding_config,
    test_provider_connection,
    update_provider_config,
)
from app.services.retrieval.cleanup import drop_model_collections
from app.services.retrieval.indexing import (
    IndexEnqueueError,
    create_and_enqueue_index_job,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/settings", tags=["settings"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUserId = Annotated[uuid.UUID, Depends(get_current_user_id)]

_ERROR_STATUS = {
    "not_found": status.HTTP_404_NOT_FOUND,
    "invalid_url": 422,
    "invalid_capabilities": 422,
    "unsupported_provider": status.HTTP_400_BAD_REQUEST,
    "encryption_not_configured": status.HTTP_503_SERVICE_UNAVAILABLE,
}


def _raise_provider_error(exc: ProviderConfigError) -> NoReturn:
    raise HTTPException(
        status_code=_ERROR_STATUS.get(exc.code, 422),
        detail=exc.message,
    ) from None


def _provider_response(config: ProviderConfig) -> ProviderConfigResponse:
    return ProviderConfigResponse(
        id=config.id,
        provider=config.provider,
        display_name=config.display_name,
        base_url=config.base_url,
        model_name=config.model_name,
        capabilities=capability_list(config),
        has_api_key=config.encrypted_api_key is not None,
        api_key_masked=api_key_hint(config),
        is_default=config.is_default,
        is_default_embedding=config.is_default_embedding,
        embedding_dimension=embedding_dimension(config),
        created_at=config.created_at,
    )


@router.get("/providers", response_model=list[ProviderConfigResponse])
def list_providers(db: DbSession, user_id: CurrentUserId) -> list[ProviderConfigResponse]:
    return [_provider_response(config) for config in list_provider_configs(db, user_id)]


@router.post(
    "/providers",
    response_model=ProviderConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_provider(
    payload: ProviderConfigCreate, db: DbSession, user_id: CurrentUserId
) -> ProviderConfigResponse:
    settings = get_settings()
    try:
        config = create_provider_config(db, user_id, payload, settings)
    except ProviderConfigError as exc:
        _raise_provider_error(exc)
    return _provider_response(config)


@router.patch("/providers/{config_id}", response_model=ProviderConfigResponse)
def update_provider(
    config_id: uuid.UUID,
    payload: ProviderConfigUpdate,
    db: DbSession,
    user_id: CurrentUserId,
) -> ProviderConfigResponse:
    settings = get_settings()
    try:
        config = update_provider_config(db, user_id, config_id, payload, settings)
    except ProviderConfigError as exc:
        _raise_provider_error(exc)
    return _provider_response(config)


@router.delete("/providers/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_provider(
    config_id: uuid.UUID, db: DbSession, user_id: CurrentUserId
) -> Response:
    try:
        delete_provider_config(db, user_id, config_id)
    except ProviderConfigError as exc:
        _raise_provider_error(exc)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/providers/{config_id}/test", response_model=ProviderTestResponse)
async def test_provider(
    config_id: uuid.UUID, db: DbSession, user_id: CurrentUserId
) -> ProviderTestResponse:
    try:
        config = get_owned_provider_config(db, user_id, config_id)
    except ProviderConfigError as exc:
        _raise_provider_error(exc)
    result = await test_provider_connection(config, get_settings())
    return ProviderTestResponse(**result)


@router.post(
    "/embeddings/rebuild",
    response_model=EmbeddingRebuildResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
def rebuild_embeddings(db: DbSession, user_id: CurrentUserId) -> EmbeddingRebuildResponse:
    """Drop the current embedding model's collections and re-index all ready documents."""
    settings = get_settings()
    config = resolve_embedding_config(db, user_id)
    if config is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No embedding provider is configured.",
        )
    try:
        dropped = drop_model_collections(
            collection_prefix=settings.qdrant_collection_prefix,
            model=config.model_name,
        )
    except VectorStoreError:
        logger.warning("Vector store unavailable while rebuilding embeddings.")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Vector store is unavailable. Please try again later.",
        ) from None

    documents = db.scalars(
        select(Document)
        .where(Document.user_id == user_id, Document.status == "ready")
        .order_by(Document.created_at, Document.id)
    ).all()
    job_ids: list[uuid.UUID] = []
    for document in documents:
        try:
            job = create_and_enqueue_index_job(
                db, document_id=document.id, user_id=user_id
            )
        except IndexEnqueueError:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Indexing job could not be queued.",
            ) from None
        job_ids.append(job.id)
    return EmbeddingRebuildResponse(
        documents=len(documents), jobs=job_ids, collections_dropped=dropped
    )
