"""Chat / RAG API: sessions, non-streaming answers and SSE streaming answers."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.adapters.llm.errors import ProviderConfigError
from app.adapters.vectorstore.factory import get_vector_store
from app.api.deps import get_current_user_id
from app.core.config import get_settings
from app.db.session import get_db
from app.models import ChatMessage, ChatSession, Document
from app.schemas.chat import (
    ChatAnswerResponse,
    ChatMessageResponse,
    ChatModelInfo,
    ChatQuestionRequest,
    ChatSessionCreate,
    ChatSessionDetailResponse,
    ChatSessionResponse,
    CitationResponse,
    MarkdownChatRequest,
)
from app.services.chat.prompts import build_markdown_messages
from app.services.chat.service import (
    ChatServiceError,
    generate_answer,
    load_history,
    persist_assistant_message,
    prepare_answer_context,
)
from app.services.chat.streaming import stream_answer_events, stream_plain_answer
from app.services.chat.types import CitationData
from app.services.providers.service import (
    build_provider_for_config,
    resolve_chat_config,
)

router = APIRouter(prefix="/chat", tags=["chat"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUserId = Annotated[uuid.UUID, Depends(get_current_user_id)]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _get_owned_session(db: Session, user_id: uuid.UUID, session_id: uuid.UUID) -> ChatSession:
    chat_session = db.scalar(
        select(ChatSession).where(
            ChatSession.id == session_id, ChatSession.user_id == user_id
        )
    )
    if chat_session is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat session not found.")
    return chat_session


def _get_owned_document(db: Session, user_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    document = db.scalar(
        select(Document).where(Document.id == document_id, Document.user_id == user_id)
    )
    if document is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")
    return document


def _citation_response(citation: CitationData) -> CitationResponse:
    return CitationResponse(
        index=citation.index,
        document_id=citation.document_id,
        page_number=citation.page_number,
        block_id=citation.block_id,
        quote=citation.quote,
        bbox=citation.bbox,
        relevance_score=citation.relevance_score,
    )


def _message_response(message: ChatMessage) -> ChatMessageResponse:
    ordered = sorted(message.citations, key=lambda item: (item.position, str(item.id)))
    return ChatMessageResponse(
        id=message.id,
        role=message.role,
        content=message.content,
        model_provider=message.model_provider,
        model_name=message.model_name,
        token_usage=message.token_usage,
        created_at=message.created_at,
        citations=[
            CitationResponse(
                index=citation.position + 1,
                document_id=citation.document_id,
                page_number=citation.page_number,
                block_id=citation.block_id,
                quote=citation.quote_text or "",
                bbox=citation.bbox,
                relevance_score=citation.relevance_score,
            )
            for citation in ordered
        ],
    )


def _session_response(chat_session: ChatSession) -> ChatSessionResponse:
    return ChatSessionResponse.model_validate(chat_session)


def _resolve_question_scope(
    db: Session,
    user_id: uuid.UUID,
    chat_session: ChatSession,
    payload: ChatQuestionRequest,
) -> uuid.UUID | None:
    if (
        chat_session.document_id is not None
        and payload.document_id is not None
        and payload.document_id != chat_session.document_id
    ):
        raise HTTPException(
            status_code=422,
            detail="Document does not match the session's document scope.",
        )
    document_id = payload.document_id or chat_session.document_id
    if document_id is None:
        if payload.page_scope:
            raise HTTPException(
                status_code=422,
                detail="page_scope requires a document-scoped session.",
            )
        return None

    document = _get_owned_document(db, user_id, document_id)
    if chat_session.document_id is None:
        chat_session.document_id = document.id
    if document.status != "ready":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document is not ready for questions yet.",
        )
    if payload.page_scope and document.page_count and max(payload.page_scope) > document.page_count:
        raise HTTPException(
            status_code=422,
            detail="page_scope exceeds the document page count.",
        )
    return document_id


def _record_user_message(
    db: Session, chat_session: ChatSession, question: str
) -> ChatMessage:
    message = ChatMessage(
        id=uuid.uuid4(),
        session_id=chat_session.id,
        role="user",
        content=question,
        created_at=_utcnow(),
    )
    if not (chat_session.title or "").strip():
        chat_session.title = question[:80]
    chat_session.updated_at = _utcnow()
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


@router.post(
    "/sessions", response_model=ChatSessionResponse, status_code=status.HTTP_201_CREATED
)
def create_chat_session(
    payload: ChatSessionCreate, db: DbSession, user_id: CurrentUserId
) -> ChatSessionResponse:
    if payload.document_id is not None:
        _get_owned_document(db, user_id, payload.document_id)
    chat_session = ChatSession(
        id=uuid.uuid4(),
        user_id=user_id,
        document_id=payload.document_id,
        title=(payload.title or "").strip()[:200],
    )
    db.add(chat_session)
    db.commit()
    db.refresh(chat_session)
    return _session_response(chat_session)


@router.get("/sessions", response_model=list[ChatSessionResponse])
def list_chat_sessions(
    db: DbSession,
    user_id: CurrentUserId,
    limit: int = 50,
    offset: int = 0,
) -> list[ChatSessionResponse]:
    limit = min(max(limit, 1), 200)
    offset = max(offset, 0)
    rows = db.scalars(
        select(ChatSession)
        .where(ChatSession.user_id == user_id)
        .order_by(ChatSession.updated_at.desc(), ChatSession.created_at.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return [_session_response(item) for item in rows]


@router.get("/sessions/{session_id}", response_model=ChatSessionDetailResponse)
def get_chat_session(
    session_id: uuid.UUID, db: DbSession, user_id: CurrentUserId
) -> ChatSessionDetailResponse:
    chat_session = _get_owned_session(db, user_id, session_id)
    messages = db.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == chat_session.id)
        .order_by(ChatMessage.created_at, ChatMessage.id)
    ).all()
    return ChatSessionDetailResponse(
        id=chat_session.id,
        document_id=chat_session.document_id,
        title=chat_session.title,
        created_at=chat_session.created_at,
        updated_at=chat_session.updated_at,
        messages=[_message_response(message) for message in messages],
    )


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_chat_session(
    session_id: uuid.UUID, db: DbSession, user_id: CurrentUserId
) -> Response:
    chat_session = _get_owned_session(db, user_id, session_id)
    db.delete(chat_session)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/sessions/{session_id}/messages", response_model=ChatAnswerResponse)
async def ask_question(
    session_id: uuid.UUID,
    payload: ChatQuestionRequest,
    db: DbSession,
    user_id: CurrentUserId,
) -> ChatAnswerResponse:
    chat_session = _get_owned_session(db, user_id, session_id)
    document_id = _resolve_question_scope(db, user_id, chat_session, payload)
    settings = get_settings()
    history = load_history(
        db,
        chat_session.id,
        max_messages=settings.rag_history_max_messages,
    )
    user_message = _record_user_message(db, chat_session, payload.question)

    try:
        prepared = await prepare_answer_context(
            db,
            get_vector_store(),
            user_id=user_id,
            session_id=chat_session.id,
            question=payload.question,
            document_id=document_id,
            page_scope=payload.page_scope,
            language=payload.language,
            answer_level=payload.answer_level,
            history=history,
            settings=settings,
            provider_factory=build_provider_for_config,
        )
        answer, token_usage = await generate_answer(prepared)
    except ChatServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None

    assistant = persist_assistant_message(
        db,
        session_id=chat_session.id,
        content=answer,
        provider_name=prepared.chat_provider,
        model_name=prepared.chat_model,
        citations=prepared.citations,
        token_usage=token_usage,
    )
    return ChatAnswerResponse(
        session_id=chat_session.id,
        message_id=assistant.id,
        user_message_id=user_message.id,
        answer=answer,
        citations=[_citation_response(item) for item in prepared.citations],
        limitations=prepared.limitations,
        model=ChatModelInfo(provider=prepared.chat_provider, name=prepared.chat_model),
        token_usage=token_usage,
    )


@router.post("/sessions/{session_id}/stream")
async def stream_question(
    session_id: uuid.UUID,
    payload: ChatQuestionRequest,
    request: Request,
    db: DbSession,
    user_id: CurrentUserId,
) -> StreamingResponse:
    chat_session = _get_owned_session(db, user_id, session_id)
    document_id = _resolve_question_scope(db, user_id, chat_session, payload)
    settings = get_settings()
    history = load_history(
        db,
        chat_session.id,
        max_messages=settings.rag_history_max_messages,
    )
    user_message = _record_user_message(db, chat_session, payload.question)

    try:
        prepared = await prepare_answer_context(
            db,
            get_vector_store(),
            user_id=user_id,
            session_id=chat_session.id,
            question=payload.question,
            document_id=document_id,
            page_scope=payload.page_scope,
            language=payload.language,
            answer_level=payload.answer_level,
            history=history,
            settings=settings,
            provider_factory=build_provider_for_config,
        )
    except ChatServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from None

    # Streaming generators must not rely on the request-scoped session lifetime:
    # open independent sessions bound to the same engine.
    bind = db.get_bind()

    def stream_session_factory() -> Session:
        return sessionmaker(bind=bind, autoflush=False, expire_on_commit=False)()

    generator = stream_answer_events(
        session_factory=stream_session_factory,
        session_id=chat_session.id,
        user_message_id=user_message.id,
        prepared=prepared,
        is_disconnected=request.is_disconnected,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/markdown/stream")
async def stream_markdown_chat(
    payload: MarkdownChatRequest,
    request: Request,
    db: DbSession,
    user_id: CurrentUserId,
) -> StreamingResponse:
    """Thin non-RAG streaming endpoint for classic Markdown mode.

    The frontend still assembles its own prompt preview; the backend only
    resolves the user's default chat provider and streams tokens (no sessions,
    no citations, no document ingestion).
    """
    settings = get_settings()
    config = resolve_chat_config(db, user_id)
    if config is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="No chat provider is configured. Add one in settings first.",
        )
    try:
        provider = build_provider_for_config(config, settings)
    except ProviderConfigError as exc:
        raise HTTPException(
            status_code=409 if exc.code == "encryption_not_configured" else 400,
            detail=exc.message,
        ) from None

    messages = build_markdown_messages(
        [{"role": message.role, "content": message.content} for message in payload.messages]
    )
    generator = stream_plain_answer(
        provider=provider,
        messages=messages,
        model=config.model_name,
        provider_name=config.provider,
        is_disconnected=request.is_disconnected,
    )
    return StreamingResponse(
        generator,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
