"""Minimal Notes API: save Q&A answers with citations as Markdown notes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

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
from app.services.notes_export import (
    render_anki_tsv,
    render_note_markdown,
    render_notes_markdown,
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


def _export_response(
    notes: list[Note], *, format: str, base_name: str, single: bool = False
) -> Response:
    if format == "anki":
        content = render_anki_tsv(notes)
        media_type = "text/tab-separated-values; charset=utf-8"
        filename = f"{base_name}-anki.tsv"
    else:
        if single and len(notes) == 1:
            content = render_note_markdown(notes[0])
        else:
            exported_at = datetime.now(UTC).isoformat(timespec="seconds")
            content = render_notes_markdown(notes, exported_at=exported_at)
        media_type = "text/markdown; charset=utf-8"
        filename = f"{base_name}.md"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/export")
def export_notes(
    db: DbSession,
    user_id: CurrentUserId,
    format: Literal["markdown", "anki"] = "markdown",
    document_id: uuid.UUID | None = None,
) -> Response:
    """Export all of the user's notes (optionally for one document)."""
    _validate_document(db, user_id, document_id)
    query = select(Note).where(Note.user_id == user_id)
    if document_id is not None:
        query = query.where(Note.document_id == document_id)
    notes = list(
        db.scalars(
            query.order_by(Note.updated_at.desc(), Note.created_at.desc(), Note.id)
        ).all()
    )
    return _export_response(notes, format=format, base_name="fox-medknowledge-notes")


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


@router.get("/{note_id}/export")
def export_note(
    note_id: uuid.UUID,
    db: DbSession,
    user_id: CurrentUserId,
    format: Literal["markdown", "anki"] = "markdown",
) -> Response:
    """Export a single note as Markdown or an Anki TSV row."""
    note = _get_owned_note(db, user_id, note_id)
    return _export_response(
        [note], format=format, base_name=f"note-{note.id}", single=True
    )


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
