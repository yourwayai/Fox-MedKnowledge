from __future__ import annotations

import uuid

from app.models import Document, Note, User
from app.services.users import LOCAL_USER_ID, ensure_local_user


def _create_document(session, user_id: uuid.UUID) -> Document:
    document = Document(
        user_id=user_id,
        filename="note-source.pdf",
        file_size=10,
        sha256=uuid.uuid4().hex.ljust(64, "0"),
        storage_key=f"{user_id}/{uuid.uuid4()}/original.pdf",
        status="ready",
        page_count=1,
    )
    session.add(document)
    session.commit()
    return document


def test_notes_crud_round_trip(api_ctx):
    client = api_ctx.client
    session = api_ctx.session_factory()
    try:
        user = ensure_local_user(session)
        document = _create_document(session, user.id)
        document_id = document.id
    finally:
        session.close()

    payload = {
        "title": "Aspirin mechanism",
        "content_md": "# Aspirin\n\n- Inhibits COX enzymes [1]\n",
        "document_id": str(document_id),
        "source_refs": [
            {
                "document_id": str(document_id),
                "page_number": 1,
                "block_id": str(uuid.uuid4()),
                "quote": "Aspirin inhibits COX",
                "bbox": [50.0, 60.0, 220.0, 90.0],
            }
        ],
    }
    created = client.post("/api/v1/notes", json=payload)
    assert created.status_code == 201
    body = created.json()
    assert body["title"] == "Aspirin mechanism"
    assert body["document_id"] == str(document_id)
    assert body["source_refs"] == payload["source_refs"]
    note_id = body["id"]

    listing = client.get("/api/v1/notes")
    assert listing.status_code == 200
    assert listing.json()["total"] == 1
    assert listing.json()["items"][0]["id"] == note_id

    detail = client.get(f"/api/v1/notes/{note_id}")
    assert detail.status_code == 200
    assert detail.json()["content_md"] == payload["content_md"]

    patched = client.patch(
        f"/api/v1/notes/{note_id}",
        json={"title": "Updated title", "content_md": "# Updated\n", "source_refs": []},
    )
    assert patched.status_code == 200
    assert patched.json()["title"] == "Updated title"
    assert patched.json()["content_md"] == "# Updated\n"
    assert patched.json()["source_refs"] == []

    deleted = client.delete(f"/api/v1/notes/{note_id}")
    assert deleted.status_code == 204
    assert client.get(f"/api/v1/notes/{note_id}").status_code == 404


def test_notes_validate_document_ownership_and_payload(api_ctx):
    client = api_ctx.client
    session = api_ctx.session_factory()
    try:
        other_user = User(id=uuid.uuid4(), display_name="Other")
        session.add(other_user)
        session.flush()
        foreign_doc = _create_document(session, other_user.id)
        foreign_doc_id = foreign_doc.id
        foreign_note = Note(
            user_id=other_user.id,
            title="Foreign",
            content_md="# Foreign",
            source_refs=[],
        )
        session.add(foreign_note)
        session.commit()
        foreign_note_id = foreign_note.id
    finally:
        session.close()

    # Another user's document cannot be attached.
    response = client.post(
        "/api/v1/notes",
        json={"title": "x", "content_md": "# x", "document_id": str(foreign_doc_id)},
    )
    assert response.status_code == 404

    # Unknown / foreign notes are invisible.
    assert client.get(f"/api/v1/notes/{foreign_note_id}").status_code == 404
    assert client.patch(f"/api/v1/notes/{foreign_note_id}", json={"title": "x"}).status_code == 404
    assert client.delete(f"/api/v1/notes/{foreign_note_id}").status_code == 404
    assert client.get("/api/v1/notes").json()["total"] == 0

    # Validation: blank title/content and oversized payloads.
    assert client.post("/api/v1/notes", json={"title": "", "content_md": "# x"}).status_code == 422
    assert client.post("/api/v1/notes", json={"title": "x", "content_md": ""}).status_code == 422
    assert (
        client.post(
            "/api/v1/notes", json={"title": "x" * 201, "content_md": "# x"}
        ).status_code
        == 422
    )
    assert LOCAL_USER_ID  # keep import used for clarity of single-user ownership
