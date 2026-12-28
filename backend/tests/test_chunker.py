from __future__ import annotations

import uuid

from app.models import Document, DocumentBlock, DocumentPage
from app.services.retrieval.chunker import (
    build_chunks,
    chunk_text,
    load_document_block_rows,
)
from app.services.users import ensure_local_user


def _seed_document(session):
    user = ensure_local_user(session)
    document = Document(
        user_id=user.id,
        filename="paper.pdf",
        file_size=100,
        sha256="c" * 64,
        storage_key=f"{user.id}/{uuid.uuid4()}/original.pdf",
        title="Mechanism Paper",
        language="en",
        page_count=2,
        status="ready",
        parse_version="pdfplumber-test",
    )
    session.add(document)
    session.flush()
    pages = {}
    for page_number in (1, 2):
        page = DocumentPage(
            document_id=document.id,
            page_number=page_number,
            width=300,
            height=400,
            text_content="",
        )
        session.add(page)
        session.flush()
        pages[page_number] = page
    session.add_all(
        [
            DocumentBlock(
                document_id=document.id,
                page_id=pages[1].id,
                block_index=0,
                block_type="paragraph",
                text_content="First paragraph on page one.",
                bbox=[50.0, 60.0, 220.0, 90.0],
                section_path=["Introduction"],
            ),
            DocumentBlock(
                document_id=document.id,
                page_id=pages[1].id,
                block_index=1,
                block_type="paragraph",
                text_content="   ",
                bbox=[50.0, 100.0, 220.0, 120.0],
            ),
            DocumentBlock(
                document_id=document.id,
                page_id=pages[2].id,
                block_index=0,
                block_type="paragraph",
                text_content="Second page paragraph about receptors.",
                bbox=[40.0, 70.0, 230.0, 110.0],
                section_path=["Results", "Binding"],
            ),
        ]
    )
    session.commit()
    return document


def test_build_chunks_preserves_page_block_bbox_and_section_metadata(db_session):
    document = _seed_document(db_session)
    rows = load_document_block_rows(db_session, document.id)
    assert [page_number for _, page_number in rows] == [1, 1, 2]

    chunks = build_chunks(document, rows)
    assert len(chunks) == 2
    first, second = chunks

    assert first.document_id == document.id
    assert first.page_number == 1
    assert first.block_type == "paragraph"
    assert first.text == "First paragraph on page one."
    assert first.bbox == [50.0, 60.0, 220.0, 90.0]
    assert first.section_path == ["Introduction"]
    assert first.language == "en"
    assert first.parser_version == "pdfplumber-test"
    assert first.chunk_index == 0

    assert second.page_number == 2
    assert second.bbox == [40.0, 70.0, 230.0, 110.0]
    assert second.section_path == ["Results", "Binding"]
    assert second.chunk_index == 1

    # Deterministic ids across rebuilds for identical blocks.
    rebuilt = build_chunks(document, load_document_block_rows(db_session, document.id))
    assert [chunk.chunk_id for chunk in rebuilt] == [chunk.chunk_id for chunk in chunks]


def test_chunk_text_short_and_empty():
    assert chunk_text("") == []
    assert chunk_text("   \n\t ") == []
    assert chunk_text("Short paragraph.") == ["Short paragraph."]
    long_whitespace = "  Short   paragraph with\nnewlines.  "
    assert chunk_text(long_whitespace) == ["Short paragraph with newlines."]


def test_chunk_text_splits_long_text_with_overlap_and_bounds():
    sentences = [f"第{index}句说明药物作用机制并讨论受体结合特征。" for index in range(1, 21)]
    text = "".join(sentences)
    chunks = chunk_text(text, max_chars=120, overlap_chars=40)

    assert len(chunks) > 3
    for chunk in chunks:
        assert 0 < len(chunk) <= 120
    # Consecutive chunks overlap by whole trailing sentences.
    overlap_found = False
    for previous, current in zip(chunks, chunks[1:], strict=False):
        tail = previous[-12:]
        if tail and tail in current:
            overlap_found = True
            break
    assert overlap_found, "expected sentence overlap between consecutive chunks"
    # All sentences are represented across the chunk set.
    joined = "".join(chunks)
    for sentence in sentences:
        assert sentence in joined


def test_chunk_text_hard_splits_unpunctuated_text():
    text = "a" * 250
    chunks = chunk_text(text, max_chars=100, overlap_chars=15)
    assert [len(chunk) for chunk in chunks] == [100, 100, 80]
    assert chunks[1][:15] == chunks[0][85:100]
    assert chunks[2][:15] == chunks[1][85:100]
    assert chunks[-1].endswith("a")
