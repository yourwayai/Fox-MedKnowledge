"""Minimal Notes API: save Q&A answers with citations as Markdown notes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user_id
from app.db.session import get_db
from app.models import Document, Note
from app.schemas.note import (
    NoteCreate,
    NoteListResponse,
    NoteResponse,
    NoteUpdate,
)

router = APIRouter(prefix="/notes", tags=["notes"])

DbSession = Annotated[Session, Depends(get_db)]
CurrentUserId = Annotated[uuid.UUID, Depends(get_current_user_id)]


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _get_owned_note(db: Session, user_id: uuid.UUID, note_id: uuid.UUID) -> Note:
    note = db.scalar(select(Note).where(Note.id == note_id, Note.user_id == user_id))
    if note is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Note not found.")
    return note


def _validate_document(
    db: Session, user_id: uuid.UUID, document_id: uuid.UUID | None
) -> None:
    if document_id is None:
        return
    exists = db.scalar(
        select(Document.id).where(Document.id == document_id, Document.user_id == user_id)
    )
    if exists is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")


@router.post("", response_model=NoteResponse, status_code=status.HTTP_201_CREATED)
def create_note(payload: NoteCreate, db: DbSession, user_id: CurrentUserId) -> NoteResponse:
    _validate_document(db, user_id, payload.document_id)
    note = Note(
        id=uuid.uuid4(),
        user_id=user_id,
        document_id=payload.document_id,
        title=payload.title.strip(),
        content_md=payload.content_md,
        source_refs=payload.source_refs,
    )
    db.add(note)
    db.commit()
    db.refresh(note)
    return NoteResponse.model_validate(note)


@router.get("", response_model=NoteListResponse)
def list_notes(
    db: DbSession,
    user_id: CurrentUserId,
    limit: int = 50,
    offset: int = 0,
) -> NoteListResponse:
    limit = min(max(limit, 1), 200)
    offset = max(offset, 0)
    base = select(Note).where(Note.user_id == user_id)
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.scalars(
        base.order_by(Note.updated_at.desc(), Note.created_at.desc(), Note.id)
        .offset(offset)
        .limit(limit)
    ).all()
    return NoteListResponse(
        items=[NoteResponse.model_validate(note) for note in rows],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get("/{note_id}", response_model=NoteResponse)
def get_note(note_id: uuid.UUID, db: DbSession, user_id: CurrentUserId) -> NoteResponse:
    return NoteResponse.model_validate(_get_owned_note(db, user_id, note_id))


@router.patch("/{note_id}", response_model=NoteResponse)
def update_note(
    note_id: uuid.UUID,
    payload: NoteUpdate,
    db: DbSession,
    user_id: CurrentUserId,
) -> NoteResponse:
    note = _get_owned_note(db, user_id, note_id)
    if payload.title is not None:
        note.title = payload.title.strip()
    if payload.content_md is not None:
        note.content_md = payload.content_md
    if payload.source_refs is not None:
        note.source_refs = payload.source_refs
    note.updated_at = _utcnow()
    db.commit()
    db.refresh(note)
    return NoteResponse.model_validate(note)


@router.delete("/{note_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_note(note_id: uuid.UUID, db: DbSession, user_id: CurrentUserId) -> Response:
    note = _get_owned_note(db, user_id, note_id)
    db.delete(note)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
