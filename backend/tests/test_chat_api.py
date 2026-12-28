from __future__ import annotations

import asyncio
import json
import uuid
from types import SimpleNamespace

import pytest
from qdrant_client import QdrantClient
from sqlalchemy import delete, select

from app.adapters.llm.errors import LLMError
from app.adapters.vectorstore.base import VectorPoint
from app.adapters.vectorstore.qdrant import QdrantVectorStoreProvider
from app.api.v1 import chat as chat_module
from app.core.config import Settings
from app.models import (
    ChatMessage,
    ChatSession,
    Document,
    DocumentBlock,
    DocumentPage,
    Job,
    MessageCitation,
    ProviderConfig,
    User,
)
from app.services.chat.service import (
    NO_EVIDENCE_ANSWERS,
    NO_EVIDENCE_LIMITATIONS,
    PreparedAnswer,
)
from app.services.chat.streaming import stream_answer_events
from app.services.chat.types import CitationData
from app.services.providers.service import capability_flags
from app.services.retrieval.collections import sanitize_model_name
from app.services.retrieval.indexing import run_index_document
from app.services.users import LOCAL_USER_ID, ensure_local_user
from tests.fakes import FakeLLMProvider

CHAT_MODEL = "chat-model"
EMBED_MODEL = "embed-model"
COLLECTION = f"fox_medknowledge_{sanitize_model_name(EMBED_MODEL)}_4"
BLOCK1_TEXT = "Aspirin irreversibly inhibits COX-1 and COX-2 enzymes."
BLOCK2_TEXT = "Clopidogrel is a prodrug requiring CYP2C19 activation."


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for frame in text.strip().split("\n\n"):
        if not frame.strip():
            continue
        event_name = None
        data = None
        for line in frame.split("\n"):
            if line.startswith("event: "):
                event_name = line[len("event: ") :]
            elif line.startswith("data: "):
                data = json.loads(line[len("data: ") :])
        assert event_name is not None and data is not None, f"malformed SSE frame: {frame!r}"
        events.append((event_name, data))
    return events


def _seed_ready_document(session, user_id: uuid.UUID) -> SimpleNamespace:
    document = Document(
        user_id=user_id,
        filename="antiplatelet.pdf",
        file_size=100,
        sha256="a" * 64,
        storage_key=f"{user_id}/{uuid.uuid4()}/original.pdf",
        title="Antiplatelet Review",
        language="en",
        page_count=2,
        status="ready",
        parse_version="pdfplumber-test",
    )
    session.add(document)
    session.flush()
    page1 = DocumentPage(
        document_id=document.id, page_number=1, width=300, height=400, text_content=""
    )
    page2 = DocumentPage(
        document_id=document.id, page_number=2, width=300, height=400, text_content=""
    )
    session.add_all([page1, page2])
    session.flush()
    block1 = DocumentBlock(
        document_id=document.id,
        page_id=page1.id,
        block_index=0,
        block_type="paragraph",
        text_content=BLOCK1_TEXT,
        bbox=[50.0, 60.0, 220.0, 90.0],
        section_path=["Mechanism"],
    )
    block2 = DocumentBlock(
        document_id=document.id,
        page_id=page2.id,
        block_index=0,
        block_type="paragraph",
        text_content=BLOCK2_TEXT,
        bbox=[40.0, 70.0, 230.0, 110.0],
        section_path=["Pharmacokinetics"],
    )
    session.add_all([block1, block2])
    session.commit()
    return SimpleNamespace(document_id=document.id, block1_id=block1.id, block2_id=block2.id)


def _seed_provider_configs(session, user_id: uuid.UUID) -> None:
    session.add_all(
        [
            ProviderConfig(
                user_id=user_id,
                provider="openai-compatible",
                display_name="Chat",
                base_url="https://api.example.com/v1",
                model_name=CHAT_MODEL,
                capabilities={"chat": True, "vision": False, "embedding": False},
                is_default=True,
                is_default_embedding=False,
            ),
            ProviderConfig(
                user_id=user_id,
                provider="openai-compatible",
                display_name="Embeddings",
                base_url="https://api.example.com/v1",
                model_name=EMBED_MODEL,
                capabilities={
                    "chat": False,
                    "vision": False,
                    "embedding": True,
                    "embedding_dimension": 4,
                },
                is_default=False,
                is_default_embedding=True,
            ),
        ]
    )
    session.commit()


def _create_plain_ready_document(session, user_id: uuid.UUID, status: str = "ready") -> Document:
    document = Document(
        user_id=user_id,
        filename="plain.pdf",
        file_size=10,
        sha256=uuid.uuid4().hex.ljust(64, "0"),
        storage_key=f"{user_id}/{uuid.uuid4()}/original.pdf",
        title="Plain",
        language="en",
        page_count=1,
        status=status,
    )
    session.add(document)
    session.commit()
    return document


@pytest.fixture
def chat_env(api_ctx, monkeypatch, tmp_path):
    store = QdrantVectorStoreProvider(client=QdrantClient(":memory:"))
    embed_provider = FakeLLMProvider(dimension=4)
    chat_provider = FakeLLMProvider(
        dimension=4,
        chat_reply="Aspirin inhibits COX enzymes [1].",
        stream_tokens=["Aspirin ", "inhibits ", "COX [1]."],
    )
    settings = Settings(
        app_encryption_key="",
        qdrant_url="",
        qdrant_local_path=str(tmp_path / "qdrant"),
        rag_top_k=4,
        rag_max_context_chars=2000,
        rag_history_max_messages=4,
        embedding_batch_size=8,
    )

    def provider_factory(config, _settings):
        flags = capability_flags(config)
        if flags["embedding"] and not flags["chat"]:
            return embed_provider
        return chat_provider

    monkeypatch.setattr(chat_module, "get_vector_store", lambda: store)
    monkeypatch.setattr(chat_module, "get_settings", lambda: settings)
    monkeypatch.setattr(chat_module, "build_provider_for_config", provider_factory)

    session = api_ctx.session_factory()
    try:
        user = ensure_local_user(session)
        seeded = _seed_ready_document(session, user.id)
        _seed_provider_configs(session, user.id)
        job = Job(
            user_id=user.id,
            document_id=seeded.document_id,
            job_type="index_document",
            status="queued",
            progress=0,
            stage="queued",
        )
        session.add(job)
        session.commit()
        result = asyncio.run(
            run_index_document(
                session,
                store,
                document_id=seeded.document_id,
                job_id=job.id,
                settings=settings,
                provider_factory=lambda config, _settings: embed_provider,
            )
        )
        assert result == "succeeded"
    finally:
        session.close()

    env = SimpleNamespace(
        client=api_ctx.client,
        store=store,
        embed_provider=embed_provider,
        chat_provider=chat_provider,
        settings=settings,
        session_factory=api_ctx.session_factory,
        document_id=seeded.document_id,
        block1_id=seeded.block1_id,
        block2_id=seeded.block2_id,
        user_id=LOCAL_USER_ID,
    )
    try:
        yield env
    finally:
        store.close()


def _create_session(client, document_id: uuid.UUID | None = None) -> str:
    payload = {"document_id": str(document_id)} if document_id is not None else {}
    response = client.post("/api/v1/chat/sessions", json=payload)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def _post_message(client, session_id: str, **payload):
    body = {"question": "How does aspirin work?", "language": "en", "answer_level": "undergraduate"}
    body.update(payload)
    return client.post(f"/api/v1/chat/sessions/{session_id}/messages", json=body)


def _stream_message(client, session_id: str, **payload) -> tuple[int, dict, str]:
    body = {"question": "Explain aspirin", "language": "en", "answer_level": "undergraduate"}
    body.update(payload)
    with client.stream(
        "POST", f"/api/v1/chat/sessions/{session_id}/stream", json=body
    ) as response:
        raw = response.read().decode("utf-8")
        return response.status_code, dict(response.headers), raw


def test_non_stream_answer_returns_citations_and_persists(chat_env):
    client = chat_env.client
    session_id = _create_session(client, chat_env.document_id)

    response = _post_message(
        client, session_id, question="How does aspirin work?", page_scope=[1]
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["answer"] == chat_env.chat_provider.chat_reply
    assert body["limitations"] == []
    assert body["model"] == {"provider": "openai-compatible", "name": CHAT_MODEL}
    assert body["token_usage"]["total_tokens"] == 15
    assert body["session_id"] == session_id
    assert len(body["citations"]) == 1

    citation = body["citations"][0]
    assert citation["index"] == 1
    assert citation["document_id"] == str(chat_env.document_id)
    assert citation["page_number"] == 1
    assert citation["block_id"] == str(chat_env.block1_id)
    assert "Aspirin" in citation["quote"]
    assert citation["bbox"] == [50.0, 60.0, 220.0, 90.0]
    assert citation["relevance_score"] is not None

    call = chat_env.chat_provider.chat_calls[-1]
    assert call["model"] == CHAT_MODEL
    system_message = call["messages"][0]
    assert system_message["role"] == "system"
    assert "SECURITY BOUNDARY" in system_message["content"]
    assert "do not contain enough evidence" in system_message["content"]
    user_message = call["messages"][-1]
    assert user_message["role"] == "user"
    assert '<document_excerpt index="1"' in user_message["content"]
    assert "Aspirin" in user_message["content"]
    assert "Clopidogrel" not in user_message["content"]
    assert "How does aspirin work?" in user_message["content"]

    detail = client.get(f"/api/v1/chat/sessions/{session_id}").json()
    assert detail["title"] == "How does aspirin work?"
    assert [message["role"] for message in detail["messages"]] == ["user", "assistant"]
    assistant = detail["messages"][1]
    assert assistant["content"] == body["answer"]
    assert assistant["model_provider"] == "openai-compatible"
    assert assistant["model_name"] == CHAT_MODEL
    assert assistant["citations"][0]["index"] == 1
    assert assistant["citations"][0]["bbox"] == [50.0, 60.0, 220.0, 90.0]

    session = chat_env.session_factory()
    try:
        stored = session.scalars(
            select(MessageCitation).where(
                MessageCitation.message_id == uuid.UUID(body["message_id"])
            )
        ).all()
        assert len(stored) == 1
        assert stored[0].position == 0
        assert stored[0].block_id == chat_env.block1_id
    finally:
        session.close()


def test_follow_up_question_includes_history_but_not_other_users_data(chat_env):
    client = chat_env.client
    session_id = _create_session(client, chat_env.document_id)
    assert _post_message(client, session_id, question="First question?").status_code == 200

    # Insert another user's vector into the same collection: must never leak.
    other_user = uuid.uuid4()
    chat_env.store.upsert(
        COLLECTION,
        [
            VectorPoint(
                id=str(uuid.uuid4()),
                vector=chat_env.embed_provider.vector_for("secret"),
                payload={
                    "user_id": str(other_user),
                    "document_id": str(uuid.uuid4()),
                    "page_number": 1,
                    "block_id": str(uuid.uuid4()),
                    "text": "SECRET OTHER USER PASSAGE",
                    "bbox": [1, 2, 3, 4],
                },
            )
        ],
    )

    response = _post_message(client, session_id, question="Second question?")
    assert response.status_code == 200
    body = response.json()
    assert all("SECRET OTHER USER PASSAGE" not in c["quote"] for c in body["citations"])

    call = chat_env.chat_provider.chat_calls[-1]
    roles = [message["role"] for message in call["messages"]]
    assert roles == ["system", "user", "assistant", "user"]
    assert call["messages"][1]["content"] == "First question?"
    assert call["messages"][2]["content"] == chat_env.chat_provider.chat_reply
    assert call["messages"][-1]["content"].endswith("Second question?")
    assert "SECRET OTHER USER PASSAGE" not in call["messages"][-1]["content"]


def test_stream_emits_sse_events_and_persists_answer(chat_env):
    client = chat_env.client
    session_id = _create_session(client, chat_env.document_id)

    status_code, headers, raw = _stream_message(client, session_id)
    assert status_code == 200
    assert headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache"
    assert headers["x-accel-buffering"] == "no"

    events = parse_sse(raw)
    names = [name for name, _ in events]
    assert names[0] == "message_start"
    assert names[-1] == "message_end"
    assert names.count("token") == 3
    assert names.count("citation") >= 1

    tokens = "".join(data["delta"] for name, data in events if name == "token")
    end = events[-1][1]
    start = events[0][1]
    assert tokens == "Aspirin inhibits COX [1]."
    assert end["answer"] == tokens
    assert end["incomplete"] is False
    assert end["message_id"] == start["message_id"]
    assert start["model"] == {"provider": "openai-compatible", "name": CHAT_MODEL}
    assert end["citations"][0]["index"] == 1
    assert end["citations"][0]["bbox"] is not None
    assert end["limitations"] == []
    assert chat_env.chat_provider.stream_calls[-1]["model"] == CHAT_MODEL

    detail = client.get(f"/api/v1/chat/sessions/{session_id}").json()
    assert [message["role"] for message in detail["messages"]] == ["user", "assistant"]
    assistant = detail["messages"][1]
    assert assistant["content"] == tokens
    assert len(assistant["citations"]) == len(end["citations"])
    assert assistant["citations"][0]["bbox"] == end["citations"][0]["bbox"]


def test_stream_error_event_keeps_partial_answer(chat_env):
    chat_env.chat_provider.stream_tokens = ["Partial ", "never sent"]
    chat_env.chat_provider.stream_error = LLMError(
        "rate_limited", "The provider rate-limited the request (HTTP 429)."
    )
    chat_env.chat_provider.stream_error_after = 1

    client = chat_env.client
    session_id = _create_session(client, chat_env.document_id)
    status_code, _, raw = _stream_message(client, session_id)
    assert status_code == 200
    assert "sk-" not in raw

    events = parse_sse(raw)
    names = [name for name, _ in events]
    assert names == ["message_start", "citation", "citation", "token", "error"]
    error = events[-1][1]
    assert error["code"] == "rate_limited"
    assert "429" in error["message"]

    detail = client.get(f"/api/v1/chat/sessions/{session_id}").json()
    assert [message["role"] for message in detail["messages"]] == ["user", "assistant"]
    assistant = detail["messages"][1]
    assert assistant["content"] == "Partial "
    assert assistant["token_usage"] == {"incomplete": True, "reason": "rate_limited"}
    assert len(assistant["citations"]) == 2


def test_non_stream_provider_failure_returns_502_without_assistant_message(chat_env):
    chat_env.chat_provider.chat_error = LLMError(
        "authentication_failed", "The provider rejected the API key (HTTP 401/403)."
    )
    client = chat_env.client
    session_id = _create_session(client, chat_env.document_id)

    response = _post_message(client, session_id)
    assert response.status_code == 502
    assert response.json()["detail"] == "The provider rejected the API key (HTTP 401/403)."

    detail = client.get(f"/api/v1/chat/sessions/{session_id}").json()
    assert [message["role"] for message in detail["messages"]] == ["user"]


def test_no_evidence_fallback_skips_model_for_non_stream_and_stream(chat_env):
    session = chat_env.session_factory()
    try:
        user = ensure_local_user(session)
        plain = _create_plain_ready_document(session, user.id)
        plain_id = plain.id
    finally:
        session.close()

    client = chat_env.client
    session_id = _create_session(client, plain_id)
    calls_before = len(chat_env.chat_provider.chat_calls)

    response = _post_message(client, session_id, question="What is the dose?")
    assert response.status_code == 200
    body = response.json()
    assert body["answer"] == NO_EVIDENCE_ANSWERS["en"]
    assert body["citations"] == []
    assert body["limitations"] == [NO_EVIDENCE_LIMITATIONS["en"]]
    assert len(chat_env.chat_provider.chat_calls) == calls_before

    stream_session_id = _create_session(client, plain_id)
    status_code, _, raw = _stream_message(
        client, stream_session_id, question="阿司匹林的剂量是多少？", language="auto"
    )
    assert status_code == 200
    events = parse_sse(raw)
    names = [name for name, _ in events]
    assert names == ["message_start", "token", "message_end"]
    assert events[1][1]["delta"] == NO_EVIDENCE_ANSWERS["zh"]
    end = events[-1][1]
    assert end["answer"] == NO_EVIDENCE_ANSWERS["zh"]
    assert end["citations"] == []
    assert end["limitations"] == [NO_EVIDENCE_LIMITATIONS["zh"]]
    assert end["incomplete"] is False
    assert len(chat_env.chat_provider.stream_calls) == 0


def test_missing_provider_configs_return_conflict(chat_env):
    client = chat_env.client
    session_id = _create_session(client, chat_env.document_id)

    session = chat_env.session_factory()
    try:
        session.execute(delete(ProviderConfig))
        session.commit()
    finally:
        session.close()

    no_chat = _post_message(client, session_id)
    assert no_chat.status_code == 409
    assert "No chat provider is configured" in no_chat.json()["detail"]

    session = chat_env.session_factory()
    try:
        session.add(
            ProviderConfig(
                user_id=LOCAL_USER_ID,
                provider="openai-compatible",
                display_name="Chat",
                base_url="https://api.example.com/v1",
                model_name=CHAT_MODEL,
                capabilities={"chat": True, "vision": False, "embedding": False},
                is_default=True,
            )
        )
        session.commit()
    finally:
        session.close()

    no_embedding = _post_message(client, session_id)
    assert no_embedding.status_code == 409
    assert "No embedding provider is configured" in no_embedding.json()["detail"]


def test_embedding_dimension_mismatch_returns_conflict(chat_env):
    session = chat_env.session_factory()
    try:
        config = session.scalar(
            select(ProviderConfig).where(ProviderConfig.model_name == EMBED_MODEL)
        )
        assert config is not None
        config.capabilities = {**config.capabilities, "embedding_dimension": 8}
        session.commit()
    finally:
        session.close()

    client = chat_env.client
    session_id = _create_session(client, chat_env.document_id)
    calls_before = len(chat_env.chat_provider.chat_calls)
    response = _post_message(client, session_id)
    assert response.status_code == 409
    detail = response.json()["detail"]
    assert "4" in detail and "8" in detail
    assert len(chat_env.chat_provider.chat_calls) == calls_before


def test_scope_validation_ownership_and_not_ready_document(chat_env):
    client = chat_env.client

    # Page scope beyond the document page count.
    session_id = _create_session(client, chat_env.document_id)
    too_far = _post_message(client, session_id, page_scope=[5])
    assert too_far.status_code == 422
    assert "page_scope exceeds" in too_far.json()["detail"]

    # Invalid pydantic values.
    assert _post_message(client, session_id, page_scope=[0]).status_code == 422
    assert _post_message(client, session_id, question="   ").status_code == 422
    assert _post_message(client, session_id, language="fr").status_code == 422

    # Document mismatch against the session scope.
    session = chat_env.session_factory()
    try:
        user = ensure_local_user(session)
        other_doc = _create_plain_ready_document(session, user.id)
        other_doc_id = other_doc.id
        failed_doc = _create_plain_ready_document(session, user.id, status="failed")
        failed_doc_id = failed_doc.id
        foreign_user = User(id=uuid.uuid4(), display_name="Foreign")
        session.add(foreign_user)
        session.flush()
        foreign_session = ChatSession(
            user_id=foreign_user.id, document_id=None, title="foreign"
        )
        session.add(foreign_session)
        session.commit()
        foreign_session_id = foreign_session.id
    finally:
        session.close()

    mismatch = _post_message(client, session_id, document_id=str(other_doc_id))
    assert mismatch.status_code == 422
    assert "does not match" in mismatch.json()["detail"]

    # Session without a document: page_scope rejected, document_id scopes it.
    open_session_id = _create_session(client)
    assert _post_message(client, open_session_id, page_scope=[1]).status_code == 422
    scoped = _post_message(client, open_session_id, document_id=str(chat_env.document_id))
    assert scoped.status_code == 200
    detail = client.get(f"/api/v1/chat/sessions/{open_session_id}").json()
    assert detail["document_id"] == str(chat_env.document_id)

    # Failed documents cannot be queried.
    failed_session_id = _create_session(client, failed_doc_id)
    not_ready = _post_message(client, failed_session_id)
    assert not_ready.status_code == 409
    assert "not ready" in not_ready.json()["detail"]

    # Foreign sessions are invisible (404) for read/ask/delete/stream.
    assert client.get(f"/api/v1/chat/sessions/{foreign_session_id}").status_code == 404
    assert _post_message(client, str(foreign_session_id)).status_code == 404
    assert _stream_message(client, str(foreign_session_id))[0] == 404
    assert client.delete(f"/api/v1/chat/sessions/{foreign_session_id}").status_code == 404

    # Delete own session cascades messages/citations.
    assert client.delete(f"/api/v1/chat/sessions/{session_id}").status_code == 204
    assert client.get(f"/api/v1/chat/sessions/{session_id}").status_code == 404
    assert client.get("/api/v1/chat/sessions").status_code == 200


def test_stream_disconnect_persists_partial_answer_and_closes_provider(chat_env):
    session = chat_env.session_factory()
    try:
        chat_session = ChatSession(user_id=LOCAL_USER_ID, document_id=None, title="partial")
        session.add(chat_session)
        session.flush()
        user_message = ChatMessage(
            session_id=chat_session.id, role="user", content="Question"
        )
        session.add(user_message)
        session.commit()
        session_id = chat_session.id
        user_message_id = user_message.id
    finally:
        session.close()

    provider = FakeLLMProvider(dimension=4, stream_tokens=["One ", "two ", "three"])
    citation = CitationData(
        index=1,
        document_id=chat_env.document_id,
        page_number=1,
        block_id=chat_env.block1_id,
        quote="Aspirin",
        bbox=[50.0, 60.0, 220.0, 90.0],
        relevance_score=0.9,
    )
    prepared = PreparedAnswer(
        session_id=session_id,
        chat_provider="openai-compatible",
        chat_model=CHAT_MODEL,
        provider=provider,
        messages=[{"role": "user", "content": "Question"}],
        citations=[citation],
        limitations=[],
        fallback_answer=None,
        language="en",
    )
    checks = {"count": 0}

    async def is_disconnected() -> bool:
        checks["count"] += 1
        return checks["count"] >= 2

    async def consume() -> list[str]:
        chunks = []
        async for chunk in stream_answer_events(
            session_factory=chat_env.session_factory,
            session_id=session_id,
            user_message_id=user_message_id,
            prepared=prepared,
            is_disconnected=is_disconnected,
        ):
            chunks.append(chunk)
        return chunks

    chunks = asyncio.run(consume())
    events = parse_sse("".join(chunks))
    names = [name for name, _ in events]
    assert names == ["message_start", "citation", "token"]
    assert events[-1][1]["delta"] == "One "
    assert provider.stream_closed == 1

    session = chat_env.session_factory()
    try:
        messages = session.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == session_id)
            .order_by(ChatMessage.created_at)
        ).all()
        assistant = next(message for message in messages if message.role == "assistant")
        assert assistant.content == "One "
        assert assistant.token_usage == {
            "incomplete": True,
            "reason": "client_disconnected",
        }
        citations = session.scalars(
            select(MessageCitation).where(MessageCitation.message_id == assistant.id)
        ).all()
        assert len(citations) == 1
    finally:
        session.close()


def test_stream_aclose_persists_partial_and_closes_provider(chat_env):
    session = chat_env.session_factory()
    try:
        chat_session = ChatSession(user_id=LOCAL_USER_ID, document_id=None, title="aclose")
        session.add(chat_session)
        session.flush()
        user_message = ChatMessage(
            session_id=chat_session.id, role="user", content="Question"
        )
        session.add(user_message)
        session.commit()
        session_id = chat_session.id
        user_message_id = user_message.id
    finally:
        session.close()

    provider = FakeLLMProvider(dimension=4, stream_tokens=["Alpha ", "beta ", "gamma"])
    prepared = PreparedAnswer(
        session_id=session_id,
        chat_provider="openai-compatible",
        chat_model=CHAT_MODEL,
        provider=provider,
        messages=[{"role": "user", "content": "Question"}],
        citations=[],
        limitations=[],
        fallback_answer=None,
        language="en",
    )

    async def consume_until_token_then_close() -> list[str]:
        generator = stream_answer_events(
            session_factory=chat_env.session_factory,
            session_id=session_id,
            user_message_id=user_message_id,
            prepared=prepared,
        )
        seen: list[str] = []
        async for chunk in generator:
            seen.append(chunk)
            if "event: token" in chunk:
                await generator.aclose()
                break
        return seen

    chunks = asyncio.run(consume_until_token_then_close())
    events = parse_sse("".join(chunks))
    assert [name for name, _ in events] == ["message_start", "token"]
    assert events[-1][1]["delta"] == "Alpha "
    assert provider.stream_closed == 1

    session = chat_env.session_factory()
    try:
        assistant = session.scalar(
            select(ChatMessage).where(
                ChatMessage.session_id == session_id, ChatMessage.role == "assistant"
            )
        )
        assert assistant is not None
        assert assistant.content == "Alpha "
        assert assistant.token_usage == {
            "incomplete": True,
            "reason": "client_disconnected",
        }
    finally:
        session.close()
