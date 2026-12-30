"""PostgreSQL runtime integration tests (run in CI against postgres:16-alpine).

Covers what SQLite/offline DDL cannot: JSONB / TEXT[] binding & filtering,
UUID columns, TIMESTAMPTZ, unique constraints, cascade deletes and the
seeded local_single_user row. Skipped when TEST_DATABASE_URL is unset.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Generator

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.session import build_engine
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

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="TEST_DATABASE_URL is not set; PostgreSQL integration tests are skipped.",
)


@pytest.fixture
def pg_session() -> Generator[Session, None, None]:
    engine = build_engine(TEST_DATABASE_URL)
    with engine.connect() as connection:
        transaction = connection.begin()
        session = Session(
            bind=connection,
            join_transaction_mode="create_savepoint",
            expire_on_commit=False,
        )
        try:
            yield session
        finally:
            session.close()
            transaction.rollback()
    engine.dispose()


def _create_document(session: Session, user_id: uuid.UUID, sha: str = "b" * 64) -> Document:
    document = Document(
        user_id=user_id,
        filename="pg-sample.pdf",
        file_size=2048,
        sha256=sha,
        storage_key=f"{user_id}/{uuid.uuid4()}/original.pdf",
    )
    session.add(document)
    session.flush()
    return document


def test_migration_seeded_local_user(pg_session: Session):
    user = pg_session.get(User, LOCAL_USER_ID)
    assert user is not None
    assert user.display_name == "Local User"
    assert user.created_at.tzinfo is not None


def test_ensure_local_user_is_idempotent_on_postgres(pg_session: Session):
    ensure_local_user(pg_session)
    ensure_local_user(pg_session)
    count = pg_session.scalar(
        select(func.count()).select_from(User).where(User.id == LOCAL_USER_ID)
    )
    assert count == 1


def test_jsonb_text_array_uuid_and_timestamptz_round_trip(pg_session: Session):
    user = ensure_local_user(pg_session)
    document = _create_document(pg_session, user.id)
    page = DocumentPage(
        document_id=document.id,
        page_number=1,
        width=595.28,
        height=841.89,
        text_content="pg page",
        parse_metadata={"parser": "pdfplumber", "rotation": 0},
    )
    pg_session.add(page)
    pg_session.flush()

    block = DocumentBlock(
        document_id=document.id,
        page_id=page.id,
        block_index=0,
        text_content="hello pg",
        bbox=[72.0, 72.5, 300.0, 120.25],
        section_path=["1. Introduction", "1.1 Scope"],
        block_metadata={"source": "pdfplumber", "nested": {"ok": True}},
    )
    pg_session.add(block)
    pg_session.commit()
    pg_session.expire_all()

    loaded = pg_session.get(DocumentBlock, block.id)
    assert loaded is not None
    assert loaded.bbox == [72.0, 72.5, 300.0, 120.25]
    assert loaded.section_path == ["1. Introduction", "1.1 Scope"]
    assert loaded.block_metadata["nested"] == {"ok": True}
    assert loaded.created_at.tzinfo is not None
    assert pg_session.get(Document, document.id).updated_at.tzinfo is not None

    # JSONB path filter (fails on SQLite JSON fallback, proves native JSONB on PG)
    found = pg_session.scalars(
        select(DocumentBlock).where(
            DocumentBlock.document_id == document.id,
            DocumentBlock.block_metadata["source"].astext == "pdfplumber",
        )
    ).all()
    assert [row.id for row in found] == [block.id]


def test_provider_capabilities_jsonb_and_encrypted_key(pg_session: Session):
    user = ensure_local_user(pg_session)
    provider = ProviderConfig(
        user_id=user.id,
        provider="openai-compatible",
        display_name="PG provider",
        model_name="gpt-test",
        capabilities={"chat": True, "vision": False, "embedding": True},
        encrypted_api_key=b"\x00\x01ciphertext",
    )
    pg_session.add(provider)
    pg_session.commit()
    pg_session.expire_all()

    loaded = pg_session.get(ProviderConfig, provider.id)
    assert loaded.capabilities == {"chat": True, "vision": False, "embedding": True}
    assert loaded.encrypted_api_key == b"\x00\x01ciphertext"


def test_unique_page_number_and_cascade_delete_on_postgres(pg_session: Session):
    user = ensure_local_user(pg_session)
    document = _create_document(pg_session, user.id)
    page = DocumentPage(document_id=document.id, page_number=1, width=300, height=400)
    pg_session.add(page)
    pg_session.flush()
    block = DocumentBlock(document_id=document.id, page_id=page.id, block_index=0)
    asset = DocumentAsset(document_id=document.id, page_id=page.id, storage_key="a.png")
    pg_session.add_all([block, asset])
    pg_session.flush()
    pg_session.add(
        ChemicalStructure(
            document_id=document.id,
            page_id=page.id,
            asset_id=asset.id,
            ocsr_engine="decimer",
            molecular_weight=180.06339,
        )
    )
    session_row = ChatSession(user_id=user.id, document_id=document.id, title="PG chat")
    pg_session.add(session_row)
    pg_session.flush()
    message = ChatMessage(session_id=session_row.id, role="assistant", content="answer")
    pg_session.add(message)
    pg_session.flush()
    pg_session.add(
        MessageCitation(
            message_id=message.id,
            document_id=document.id,
            page_number=1,
            block_id=block.id,
            quote_text="hello pg",
            bbox=[72.0, 72.5, 300.0, 120.25],
        )
    )
    job = Job(user_id=user.id, document_id=document.id, job_type="parse_pdf")
    note = Note(user_id=user.id, document_id=document.id, title="PG note", content_md="# note")
    pg_session.add_all([job, note])
    pg_session.commit()

    pg_session.add(DocumentPage(document_id=document.id, page_number=1, width=300, height=400))
    with pytest.raises(IntegrityError):
        pg_session.commit()
    pg_session.rollback()

    # Re-fetch after rollback (outer transaction still intact).
    document = pg_session.get(Document, document.id)
    pg_session.delete(document)
    pg_session.commit()

    for model in (DocumentPage, DocumentBlock, DocumentAsset, ChemicalStructure, Job):
        assert pg_session.scalars(select(model).where(model.document_id == document.id)).all() == []
    assert pg_session.get(ChatSession, session_row.id) is not None
    assert pg_session.get(ChatSession, session_row.id).document_id is None
    assert pg_session.get(MessageCitation, message.id) is None
    assert pg_session.get(Note, note.id).document_id is None


def test_job_progress_check_constraint_on_postgres(pg_session: Session):
    user = ensure_local_user(pg_session)
    pg_session.add(Job(user_id=user.id, job_type="parse_pdf", progress=101))
    with pytest.raises(IntegrityError):
        pg_session.commit()
    pg_session.rollback()


def test_provider_embedding_default_and_citation_position_round_trip(pg_session: Session):
    user = ensure_local_user(pg_session)
    config = ProviderConfig(
        user_id=user.id,
        provider="openai-compatible",
        display_name="Embeddings",
        base_url="https://api.example.com/v1",
        model_name="bge-m3",
        capabilities={
            "chat": False,
            "vision": False,
            "embedding": True,
            "embedding_dimension": 1024,
        },
        is_default_embedding=True,
    )
    pg_session.add(config)
    document = _create_document(pg_session, user.id, sha="e" * 64)
    chat_session = ChatSession(user_id=user.id, document_id=document.id, title="pg chat")
    pg_session.add(chat_session)
    pg_session.flush()
    message = ChatMessage(
        session_id=chat_session.id, role="assistant", content="answer [1]"
    )
    pg_session.add(message)
    pg_session.flush()
    citation = MessageCitation(
        message_id=message.id,
        document_id=document.id,
        page_number=1,
        quote_text="quote",
        bbox=[1.0, 2.0, 3.0, 4.0],
        relevance_score=0.5,
        position=2,
    )
    pg_session.add(citation)
    pg_session.flush()

    pg_session.expire_all()
    stored_config = pg_session.get(ProviderConfig, config.id)
    stored_citation = pg_session.get(MessageCitation, citation.id)
    assert stored_config is not None and stored_config.is_default_embedding is True
    assert stored_config.capabilities["embedding_dimension"] == 1024
    assert stored_citation is not None and stored_citation.position == 2


def test_structure_correction_and_validation_details_round_trip(pg_session: Session):
    user = ensure_local_user(pg_session)
    document = _create_document(pg_session, user.id, sha="f" * 64)
    page = DocumentPage(
        document_id=document.id,
        page_number=1,
        width=300,
        height=400,
        parse_metadata={"parser": "pdfplumber"},
    )
    pg_session.add(page)
    pg_session.flush()
    asset = DocumentAsset(
        document_id=document.id,
        page_id=page.id,
        asset_type="chemical_candidate",
        storage_key=f"{user.id}/{document.id}/assets/{uuid.uuid4()}.png",
        bbox=[10.0, 20.0, 110.0, 90.0],
        caption="Scheme 1",
    )
    pg_session.add(asset)
    pg_session.flush()
    structure = ChemicalStructure(
        document_id=document.id,
        page_id=page.id,
        asset_id=asset.id,
        ocsr_engine="disabled",
        raw_smiles=None,
        corrected_smiles="CC(=O)Oc1ccccc1C(=O)O",
        canonical_smiles="CC(=O)Oc1ccccc1C(=O)O",
        validation_status="valid",
        validation_details={
            "candidate": {"is_candidate": True, "score": 0.9},
            "warnings": [],
            "revisions": [{"smiles": "CC(=O)Oc1ccccc1C(=O)O", "note": "manual"}],
        },
        user_corrected=True,
    )
    pg_session.add(structure)
    pg_session.flush()

    pg_session.expire_all()
    stored = pg_session.get(ChemicalStructure, structure.id)
    assert stored is not None
    assert stored.raw_smiles is None
    assert stored.corrected_smiles == "CC(=O)Oc1ccccc1C(=O)O"
    assert stored.user_corrected is True
    assert stored.validation_details["revisions"][0]["note"] == "manual"
    assert stored.validation_details["candidate"]["is_candidate"] is True
