from __future__ import annotations

import uuid

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.exc import IntegrityError

from app.models import (
    ChatMessage,
    ChatSession,
    ChemicalStructure,
    Document,
    DocumentAsset,
    DocumentBlock,
    DocumentPage,
    Job,
    MessageCitation,
    Note,
    ProviderConfig,
    User,
)
from app.services.users import LOCAL_USER_ID, ensure_local_user

EXPECTED_TABLES = {
    "users",
    "provider_configs",
    "documents",
    "document_pages",
    "document_blocks",
    "document_assets",
    "chemical_structures",
    "chat_sessions",
    "chat_messages",
    "message_citations",
    "jobs",
    "notes",
}


def _make_document(session, user_id: uuid.UUID, *, sha256: str = "a" * 64) -> Document:
    document = Document(
        user_id=user_id,
        filename="sample.pdf",
        file_size=1024,
        sha256=sha256,
        storage_key=f"users/{user_id}/documents/doc/original.pdf",
    )
    session.add(document)
    session.flush()
    return document


def test_twelve_tables_registered(sqlite_engine):
    tables = set(inspect(sqlite_engine).get_table_names())
    assert tables == EXPECTED_TABLES


def test_local_user_is_created_once_and_deterministic(db_session):
    first = ensure_local_user(db_session)
    second = ensure_local_user(db_session)

    assert first.id == LOCAL_USER_ID == second.id
    assert first.display_name == "Local User"
    users = db_session.scalars(select(User)).all()
    assert len(users) == 1


def test_document_defaults_and_relationships(db_session):
    user = ensure_local_user(db_session)
    document = _make_document(db_session, user.id)

    assert document.status == "uploaded"
    assert document.language == "unknown"
    assert document.page_count == 0
    assert document.mime_type == "application/pdf"

    page = DocumentPage(
        document_id=document.id,
        page_number=1,
        width=595.28,
        height=841.89,
        text_content="hello",
    )
    db_session.add(page)
    db_session.flush()

    block = DocumentBlock(
        document_id=document.id,
        page_id=page.id,
        block_index=0,
        block_type="paragraph",
        text_content="hello",
        bbox=[72.0, 72.0, 300.0, 120.0],
        section_path=["1. Introduction"],
        block_metadata={"source": "pymupdf"},
    )
    asset = DocumentAsset(
        document_id=document.id,
        page_id=page.id,
        asset_type="chemical_candidate",
        storage_key="users/u/documents/d/assets/a.png",
        bbox=[100.0, 200.0, 220.0, 300.0],
        caption="Figure 1",
        source_block_id=block.id,
    )
    db_session.add_all([block, asset])
    db_session.flush()

    structure = ChemicalStructure(
        document_id=document.id,
        page_id=page.id,
        asset_id=asset.id,
        ocsr_engine="decimer",
        raw_smiles="CCO",
        canonical_smiles="CCO",
        molecular_formula="C2H6O",
        molecular_weight=46.06844,
        validation_status="valid",
    )
    db_session.add(structure)
    db_session.commit()

    assert page.parse_metadata == {}
    assert block.bbox == [72.0, 72.0, 300.0, 120.0]
    assert block.block_metadata == {"source": "pymupdf"}
    assert block.section_path == ["1. Introduction"]
    assert structure.user_corrected is False
    assert float(structure.molecular_weight) == pytest.approx(46.06844)
    assert document.pages == [page]
    assert document.blocks == [block]
    assert document.assets == [asset]
    assert document.structures == [structure]


def test_page_number_is_unique_per_document(db_session):
    user = ensure_local_user(db_session)
    document = _make_document(db_session, user.id)
    db_session.add(DocumentPage(document_id=document.id, page_number=1, width=100, height=100))
    db_session.commit()

    db_session.add(DocumentPage(document_id=document.id, page_number=1, width=100, height=100))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_block_index_is_unique_per_page(db_session):
    user = ensure_local_user(db_session)
    document = _make_document(db_session, user.id)
    page = DocumentPage(document_id=document.id, page_number=1, width=100, height=100)
    db_session.add(page)
    db_session.flush()

    db_session.add(DocumentBlock(document_id=document.id, page_id=page.id, block_index=0))
    db_session.commit()

    db_session.add(DocumentBlock(document_id=document.id, page_id=page.id, block_index=0))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_job_progress_check_constraint(db_session):
    user = ensure_local_user(db_session)
    db_session.add(Job(user_id=user.id, job_type="parse_pdf", progress=101))
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()


def test_provider_chat_note_models(db_session):
    user = ensure_local_user(db_session)
    document = _make_document(db_session, user.id)

    provider = ProviderConfig(
        user_id=user.id,
        provider="openai-compatible",
        display_name="My provider",
        model_name="gpt-test",
        encrypted_api_key=b"ciphertext",
    )
    session_row = ChatSession(user_id=user.id, document_id=document.id, title="Q&A")
    note = Note(user_id=user.id, document_id=document.id, title="Note", content_md="# Hi")
    db_session.add_all([provider, session_row, note])
    db_session.flush()

    message = ChatMessage(session_id=session_row.id, role="assistant", content="answer")
    db_session.add(message)
    db_session.flush()
    citation = MessageCitation(
        message_id=message.id,
        document_id=document.id,
        page_number=2,
        quote_text="quote",
        bbox=[1.0, 2.0, 3.0, 4.0],
        relevance_score=0.9,
    )
    db_session.add(citation)
    db_session.commit()

    assert provider.capabilities == {}
    assert provider.is_default is False
    assert note.source_refs == []
    assert session_row.messages == [message]
    assert message.citations == [citation]


def test_deleting_document_cascades_children(db_session):
    user = ensure_local_user(db_session)
    document = _make_document(db_session, user.id)
    page = DocumentPage(document_id=document.id, page_number=1, width=100, height=100)
    db_session.add(page)
    db_session.flush()
    block = DocumentBlock(document_id=document.id, page_id=page.id, block_index=0)
    asset = DocumentAsset(
        document_id=document.id, page_id=page.id, storage_key="k.png"
    )
    db_session.add_all([block, asset])
    db_session.flush()
    db_session.add(
        ChemicalStructure(
            document_id=document.id, page_id=page.id, asset_id=asset.id, ocsr_engine="decimer"
        )
    )
    db_session.commit()

    db_session.delete(document)
    db_session.commit()

    for model in (DocumentPage, DocumentBlock, DocumentAsset, ChemicalStructure):
        assert db_session.scalars(select(model)).all() == []
