"""RAG retrieval + answer preparation/persistence for document-grounded Q&A."""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm.base import LLMProvider
from app.adapters.llm.errors import LLMError, ProviderConfigError
from app.adapters.vectorstore.base import VectorStoreProvider
from app.adapters.vectorstore.errors import VectorStoreError
from app.core.config import Settings
from app.models import ChatMessage, ChatSession, MessageCitation
from app.services.chat.prompts import (
    build_messages,
    resolve_answer_language,
)
from app.services.chat.types import CitationData, Evidence
from app.services.providers.service import (
    build_provider_for_config,
    embedding_dimension,
    resolve_chat_config,
    resolve_embedding_config,
    set_embedding_dimension,
)
from app.services.retrieval.collections import collection_name

logger = logging.getLogger(__name__)

NO_EVIDENCE_ANSWERS = {
    "zh": (
        "当前文档中没有检索到足够的相关依据来回答这个问题。"
        "请确认文档已完成解析与索引，或换一种问法、指定更相关的页码范围。"
    ),
    "en": (
        "The uploaded documents do not contain enough relevant evidence to answer this "
        "question. Make sure the document is parsed and indexed, or rephrase the question "
        "or widen the page scope."
    ),
}

NO_EVIDENCE_LIMITATIONS = {
    "zh": "未检索到相关文档片段，未调用模型生成回答。",
    "en": "No relevant document passages were retrieved, so no model answer was generated.",
}

TRUNCATION_LIMITATION = {
    "zh": "部分检索片段因上下文预算限制被省略。",
    "en": "Some retrieved passages were omitted to fit the context budget.",
}

QUOTE_MAX_CHARS = 280


class ChatServiceError(Exception):
    def __init__(self, code: str, message: str, status_code: int = 409):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code


@dataclass
class PreparedAnswer:
    session_id: uuid.UUID
    chat_provider: str
    chat_model: str
    provider: LLMProvider
    messages: list[dict[str, Any]]
    citations: list[CitationData]
    limitations: list[str]
    fallback_answer: str | None
    language: str


def load_history(
    session: Session,
    session_id: uuid.UUID,
    *,
    max_messages: int,
    exclude_message_id: uuid.UUID | None = None,
) -> list[dict[str, str]]:
    rows = session.scalars(
        select(ChatMessage)
        .where(ChatMessage.session_id == session_id)
        .order_by(ChatMessage.created_at, ChatMessage.id)
    ).all()
    history: list[dict[str, str]] = []
    for message in rows:
        if exclude_message_id is not None and message.id == exclude_message_id:
            continue
        if message.role in ("user", "assistant") and (message.content or "").strip():
            history.append({"role": message.role, "content": message.content})
    if max_messages > 0:
        return history[-max_messages:]
    return []


def _parse_evidence(
    hits: list[dict[str, Any]],
    *,
    user_id: uuid.UUID,
    document_id: uuid.UUID | None,
    page_scope: list[int] | None,
    max_context_chars: int,
) -> tuple[list[Evidence], bool]:
    evidence: list[Evidence] = []
    total_chars = 0
    truncated = False
    page_set = set(page_scope) if page_scope else None

    for hit in hits:
        payload = hit.get("payload") or {}
        # Defense in depth: never trust the vector store filter alone.
        if str(payload.get("user_id")) != str(user_id):
            continue
        if document_id is not None and str(payload.get("document_id")) != str(document_id):
            continue
        try:
            page_number = int(payload.get("page_number"))
        except (TypeError, ValueError):
            continue
        if page_set is not None and page_number not in page_set:
            continue
        text = str(payload.get("text") or "").strip()
        if not text:
            continue
        try:
            doc_uuid = uuid.UUID(str(payload.get("document_id")))
        except (TypeError, ValueError):
            continue
        if total_chars + len(text) > max_context_chars and evidence:
            truncated = True
            break
        block_id: uuid.UUID | None = None
        if payload.get("block_id"):
            try:
                block_id = uuid.UUID(str(payload["block_id"]))
            except (TypeError, ValueError):
                block_id = None
        raw_bbox = payload.get("bbox")
        bbox = (
            [float(value) for value in raw_bbox]
            if isinstance(raw_bbox, list) and len(raw_bbox) == 4
            else None
        )
        section_path = payload.get("section_path")
        index = len(evidence) + 1
        evidence.append(
            Evidence(
                index=index,
                chunk_id=str(payload.get("chunk_id") or hit.get("id") or index),
                document_id=doc_uuid,
                page_number=page_number,
                block_id=block_id,
                text=text,
                bbox=bbox,
                section_path=section_path if isinstance(section_path, list) else None,
                score=float(hit.get("score") or 0.0),
                document_title=payload.get("document_title"),
            )
        )
        total_chars += len(text)
    return evidence, truncated


async def prepare_answer_context(
    session: Session,
    vector_store: VectorStoreProvider,
    *,
    user_id: uuid.UUID,
    session_id: uuid.UUID,
    question: str,
    document_id: uuid.UUID | None,
    page_scope: list[int] | None,
    language: str,
    answer_level: str,
    history: list[dict[str, str]],
    settings: Settings,
    provider_factory: Any = build_provider_for_config,
) -> PreparedAnswer:
    chat_config = resolve_chat_config(session, user_id)
    if chat_config is None:
        raise ChatServiceError(
            "chat_provider_not_configured",
            "No chat provider is configured. Add one in settings first.",
            409,
        )
    embedding_config = resolve_embedding_config(session, user_id)
    if embedding_config is None:
        raise ChatServiceError(
            "embedding_provider_not_configured",
            "No embedding provider is configured. Add one in settings first.",
            409,
        )

    try:
        chat_provider = provider_factory(chat_config, settings)
        embedding_provider = provider_factory(embedding_config, settings)
    except ProviderConfigError as exc:
        raise ChatServiceError(
            exc.code, exc.message, 409 if exc.code == "encryption_not_configured" else 400
        ) from exc

    resolved_language = resolve_answer_language(language, question)

    try:
        vectors = await embedding_provider.embed(
            [question], model=embedding_config.model_name
        )
    except LLMError as exc:
        raise ChatServiceError(
            "retrieval_failed",
            "Embedding request failed. Check the embedding provider configuration.",
            502,
        ) from exc
    if not vectors or not vectors[0]:
        raise ChatServiceError(
            "retrieval_failed", "The embedding provider returned no vector.", 502
        )
    dimension = len(vectors[0])
    expected_dimension = embedding_dimension(embedding_config)
    if expected_dimension is not None and expected_dimension != dimension:
        raise ChatServiceError(
            "embedding_dimension_mismatch",
            f"Embedding dimension {dimension} does not match the configured dimension "
            f"{expected_dimension}.",
            409,
        )
    if expected_dimension is None:
        set_embedding_dimension(embedding_config, dimension)
        session.commit()

    collection = collection_name(
        settings.qdrant_collection_prefix, embedding_config.model_name, dimension
    )
    filters: dict[str, Any] = {"user_id": str(user_id)}
    if document_id is not None:
        filters["document_id"] = str(document_id)
    if page_scope:
        filters["page_numbers"] = sorted(set(int(page) for page in page_scope))

    try:
        hits = vector_store.search(
            collection,
            vectors[0],
            limit=max(1, settings.rag_top_k),
            filters=filters,
        )
    except VectorStoreError as exc:
        raise ChatServiceError(
            "retrieval_failed", "Vector search failed. Please try again later.", 502
        ) from exc

    evidence, truncated = _parse_evidence(
        hits,
        user_id=user_id,
        document_id=document_id,
        page_scope=page_scope,
        max_context_chars=max(1, settings.rag_max_context_chars),
    )

    limitations: list[str] = []
    if truncated:
        limitations.append(TRUNCATION_LIMITATION[resolved_language])

    if not evidence:
        limitations.insert(0, NO_EVIDENCE_LIMITATIONS[resolved_language])
        return PreparedAnswer(
            session_id=session_id,
            chat_provider=chat_config.provider,
            chat_model=chat_config.model_name,
            provider=chat_provider,
            messages=[],
            citations=[],
            limitations=limitations,
            fallback_answer=NO_EVIDENCE_ANSWERS[resolved_language],
            language=resolved_language,
        )

    citations = [
        CitationData(
            index=item.index,
            document_id=item.document_id,
            page_number=item.page_number,
            block_id=item.block_id,
            quote=item.text[:QUOTE_MAX_CHARS],
            bbox=item.bbox,
            relevance_score=round(item.score, 6),
        )
        for item in evidence
    ]
    messages = build_messages(
        question=question,
        evidence=evidence,
        history=history,
        language=resolved_language,
        answer_level=answer_level,
    )
    return PreparedAnswer(
        session_id=session_id,
        chat_provider=chat_config.provider,
        chat_model=chat_config.model_name,
        provider=chat_provider,
        messages=messages,
        citations=citations,
        limitations=limitations,
        fallback_answer=None,
        language=resolved_language,
    )


async def generate_answer(prepared: PreparedAnswer) -> tuple[str, dict[str, int] | None]:
    if prepared.fallback_answer is not None:
        return prepared.fallback_answer, None
    try:
        result = await prepared.provider.chat(
            prepared.messages, model=prepared.chat_model, temperature=0.2
        )
    except LLMError as exc:
        raise ChatServiceError(exc.code, exc.message, 502) from exc
    answer = (result.content or "").strip()
    if not answer:
        raise ChatServiceError(
            "empty_response", "The model returned an empty answer.", 502
        )
    return answer, result.token_usage


def persist_assistant_message(
    session: Session,
    *,
    session_id: uuid.UUID,
    content: str,
    provider_name: str,
    model_name: str,
    citations: list[CitationData],
    token_usage: dict[str, Any] | None = None,
    message_id: uuid.UUID | None = None,
) -> ChatMessage:
    message = ChatMessage(
        id=message_id or uuid.uuid4(),
        session_id=session_id,
        role="assistant",
        content=content,
        model_provider=provider_name,
        model_name=model_name,
        token_usage=token_usage,
        created_at=datetime.now(UTC),
    )
    session.add(message)
    session.flush()
    for citation in citations:
        session.add(
            MessageCitation(
                message_id=message.id,
                document_id=citation.document_id,
                page_number=citation.page_number,
                block_id=citation.block_id,
                quote_text=citation.quote,
                bbox=citation.bbox,
                relevance_score=citation.relevance_score,
                position=max(citation.index - 1, 0),
            )
        )
    chat_session = session.get(ChatSession, session_id)
    if chat_session is not None:
        chat_session.updated_at = datetime.now(UTC)
    session.commit()
    return message
