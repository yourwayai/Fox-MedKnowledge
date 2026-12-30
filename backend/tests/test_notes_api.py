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


def test_notes_export_markdown_and_anki(api_ctx):
    client = api_ctx.client
    session = api_ctx.session_factory()
    try:
        user = ensure_local_user(session)
        document = _create_document(session, user.id)
        document_id = document.id
    finally:
        session.close()

    created = client.post(
        "/api/v1/notes",
        json={
            "title": "Aspirin & COX",
            "content_md": "# Aspirin\n\n- Inhibits COX [1]\n- Second line\twith tab",
            "document_id": str(document_id),
            "source_refs": [
                {"page_number": 3, "quote": "Aspirin inhibits COX"},
                {"quote": ""},
            ],
        },
    )
    assert created.status_code == 201
    note_id = created.json()["id"]
    # A second note without a document, to test filtering.
    other = client.post("/api/v1/notes", json={"title": "Other note", "content_md": "Body"})
    assert other.status_code == 201
    other_id = other.json()["id"]

    markdown = client.get("/api/v1/notes/export")
    assert markdown.status_code == 200
    assert markdown.headers["content-type"].startswith("text/markdown")
    assert markdown.headers["content-disposition"] == (
        'attachment; filename="fox-medknowledge-notes.md"'
    )
    assert markdown.headers["x-content-type-options"] == "nosniff"
    md_text = markdown.text
    assert "# Fox-MedKnowledge Study Notes" in md_text
    assert "Notes: 2" in md_text
    assert "## Aspirin & COX" in md_text
    assert "Inhibits COX [1]" in md_text
    assert '### Sources' in md_text
    assert '- Page 3 · "Aspirin inhibits COX"' in md_text
    assert "## Other note" in md_text

    anki = client.get("/api/v1/notes/export?format=anki")
    assert anki.status_code == 200
    assert anki.headers["content-type"].startswith("text/tab-separated-values")
    assert anki.headers["content-disposition"] == (
        'attachment; filename="fox-medknowledge-notes-anki.tsv"'
    )
    lines = [line for line in anki.text.splitlines() if line.strip()]
    assert len(lines) == 2
    by_front = {line.split("\t")[0]: line.split("\t") for line in lines}
    aspirin_fields = by_front["Aspirin &amp; COX"]
    assert len(aspirin_fields) == 3
    assert "<br>" in aspirin_fields[1]
    assert "\t" not in aspirin_fields[1]
    assert "Second line    with tab" in aspirin_fields[1]
    assert "Sources:" in aspirin_fields[1]
    assert "Page 3" in aspirin_fields[1]
    assert aspirin_fields[2] == f"fox-medknowledge doc-{str(document_id)[:8]}"
    assert by_front["Other note"][2] == "fox-medknowledge"

    # Filter by document.
    filtered = client.get(f"/api/v1/notes/export?format=anki&document_id={document_id}")
    assert filtered.status_code == 200
    assert len([line for line in filtered.text.splitlines() if line.strip()]) == 1
    assert "Other note" not in filtered.text

    # Single-note Markdown export.
    single = client.get(f"/api/v1/notes/{note_id}/export")
    assert single.status_code == 200
    assert single.headers["content-disposition"] == (
        f'attachment; filename="note-{note_id}.md"'
    )
    assert single.text.startswith("# Aspirin & COX")
    assert "## Sources" in single.text
    single_tsv = client.get(f"/api/v1/notes/{note_id}/export?format=anki")
    assert single_tsv.headers["content-disposition"] == (
        f'attachment; filename="note-{note_id}-anki.tsv"'
    )
    assert len([line for line in single_tsv.text.splitlines() if line.strip()]) == 1

    # Invalid format is rejected by FastAPI validation.
    assert client.get("/api/v1/notes/export?format=pdf").status_code == 422
    # Foreign / unknown notes cannot be exported.
    assert client.get(f"/api/v1/notes/{uuid.uuid4()}/export").status_code == 404
    # A second note id is still reachable through the export filter.
    assert other_id != note_id


def test_notes_export_is_owner_scoped_and_handles_empty(api_ctx):
    client = api_ctx.client
    session = api_ctx.session_factory()
    try:
        other_user = User(id=uuid.uuid4(), display_name="Other")
        session.add(other_user)
        session.flush()
        foreign_doc = _create_document(session, other_user.id)
        session.add(
            Note(
                user_id=other_user.id,
                title="Foreign secret",
                content_md="# Secret",
                source_refs=[],
            )
        )
        session.commit()
        foreign_doc_id = foreign_doc.id
    finally:
        session.close()

    empty_md = client.get("/api/v1/notes/export")
    assert empty_md.status_code == 200
    assert "_No notes._" in empty_md.text
    assert "Foreign secret" not in empty_md.text
    empty_tsv = client.get("/api/v1/notes/export?format=anki")
    assert empty_tsv.status_code == 200
    assert empty_tsv.text == ""
    # Another user's document filter is rejected with 404.
    assert (
        client.get(f"/api/v1/notes/export?document_id={foreign_doc_id}").status_code == 404
    )


def test_notes_export_helpers_ignore_malformed_refs():
    from app.services.notes_export import render_anki_tsv, render_note_markdown

    note = Note(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        title="  ",
        content_md="Body with <b>html</b> & tabs\nnext line",
        source_refs=[
            {"page_number": 2, "quote": "line one\nline two"},
            "not-a-dict",
            {"quote": ""},
            {"document_id": str(uuid.uuid4()), "page_number": 5},
        ],
    )
    markdown = render_note_markdown(note)
    assert markdown.startswith("# Untitled note")
    assert '- Page 2 · "line one line two"' in markdown
    assert "- Page 5" in markdown
    tsv = render_anki_tsv([note])
    fields = tsv.rstrip("\n").split("\t")
    assert fields[0] == "Untitled note"
    assert len(fields) == 3
    assert "&lt;b&gt;html&lt;/b&gt; &amp; tabs<br>next line" in fields[1]
    assert "Sources:" in fields[1]
    assert fields[2] == "fox-medknowledge"
