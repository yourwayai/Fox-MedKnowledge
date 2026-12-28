"""SSE event streaming for chat answers with disconnect/cancel persistence."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.llm.errors import LLMError
from app.services.chat.service import PreparedAnswer, persist_assistant_message

logger = logging.getLogger(__name__)


def sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


async def stream_answer_events(
    *,
    session_factory: Callable[[], Session],
    session_id: uuid.UUID,
    user_message_id: uuid.UUID,
    prepared: PreparedAnswer,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
    assistant_message_id: uuid.UUID | None = None,
) -> AsyncIterator[str]:
    """Yield SSE frames: message_start, citation*, token*, message_end | error.

    If the client disconnects or the task is cancelled mid-stream, the partial
    answer is still persisted (marked incomplete) and the provider stream is closed.
    """
    assistant_id = assistant_message_id or uuid.uuid4()
    yield sse_event(
        "message_start",
        {
            "session_id": str(session_id),
            "user_message_id": str(user_message_id),
            "message_id": str(assistant_id),
            "model": {"provider": prepared.chat_provider, "name": prepared.chat_model},
        },
    )
    for citation in prepared.citations:
        yield sse_event("citation", citation.to_event())

    tokens: list[str] = []
    disconnected = False
    error_code: str | None = None
    error_message: str | None = None
    persisted = False

    def persist(content: str, usage: dict | None, include_citations: bool) -> None:
        session = session_factory()
        try:
            persist_assistant_message(
                session,
                session_id=session_id,
                message_id=assistant_id,
                content=content,
                provider_name=prepared.chat_provider,
                model_name=prepared.chat_model,
                citations=prepared.citations if include_citations else [],
                token_usage=usage,
            )
        finally:
            session.close()

    try:
        if prepared.fallback_answer is not None:
            tokens.append(prepared.fallback_answer)
            yield sse_event("token", {"delta": prepared.fallback_answer})
        else:
            stream = prepared.provider.stream_chat(
                prepared.messages, model=prepared.chat_model
            )
            try:
                async for delta in stream:
                    if is_disconnected is not None and await is_disconnected():
                        disconnected = True
                        break
                    if not delta:
                        continue
                    tokens.append(delta)
                    yield sse_event("token", {"delta": delta})
            finally:
                aclose = getattr(stream, "aclose", None)
                if callable(aclose):
                    try:
                        await aclose()
                    except Exception:  # noqa: BLE001 - best-effort stream cleanup
                        logger.debug("Ignoring error while closing provider stream.")

            if not disconnected and not tokens:
                error_code = "empty_response"
                error_message = "The model returned an empty answer."
                yield sse_event("error", {"code": error_code, "message": error_message})

        answer = "".join(tokens)
        if error_code is None and not disconnected:
            persist(answer, None, include_citations=True)
            persisted = True
            yield sse_event(
                "message_end",
                {
                    "message_id": str(assistant_id),
                    "session_id": str(session_id),
                    "answer": answer,
                    "citations": [citation.to_event() for citation in prepared.citations],
                    "limitations": prepared.limitations,
                    "model": {
                        "provider": prepared.chat_provider,
                        "name": prepared.chat_model,
                    },
                    "incomplete": False,
                },
            )
    except asyncio.CancelledError:
        disconnected = True
        raise
    except LLMError as exc:
        error_code = exc.code
        error_message = exc.message
        yield sse_event("error", {"code": error_code, "message": error_message})
    except Exception:  # noqa: BLE001 - emit a safe error event, never leak internals
        logger.exception(
            "Unexpected failure while streaming an answer for session %s", session_id
        )
        error_code = "upstream_error"
        error_message = "The model request failed."
        yield sse_event("error", {"code": error_code, "message": error_message})
    finally:
        if not persisted:
            answer = "".join(tokens)
            if answer:
                reason = (
                    "client_disconnected"
                    if disconnected or error_code is None
                    else error_code
                )
                try:
                    persist(
                        answer,
                        {"incomplete": True, "reason": reason},
                        include_citations=error_code is None or bool(tokens),
                    )
                except Exception:  # noqa: BLE001 - persistence is best-effort here
                    logger.exception(
                        "Failed to persist partial answer for session %s", session_id
                    )


async def stream_plain_answer(
    *,
    provider: Any,
    messages: list[dict[str, str]],
    model: str,
    provider_name: str,
    is_disconnected: Callable[[], Awaitable[bool]] | None = None,
) -> AsyncIterator[str]:
    """Thin non-RAG SSE stream used by classic Markdown mode (no persistence)."""
    model_info = {"provider": provider_name, "name": model}
    yield sse_event("start", {"model": model_info})
    stream = provider.stream_chat(messages, model=model)
    try:
        async for delta in stream:
            if is_disconnected is not None and await is_disconnected():
                return
            if not delta:
                continue
            yield sse_event("token", {"delta": delta})
        yield sse_event("done", {"model": model_info})
    except LLMError as exc:
        yield sse_event("error", {"code": exc.code, "message": exc.message})
    except Exception:  # noqa: BLE001 - emit a safe error event, never leak internals
        logger.exception("Unexpected failure while streaming a Markdown answer")
        yield sse_event("error", {"code": "upstream_error", "message": "The model request failed."})
    finally:
        aclose = getattr(stream, "aclose", None)
        if callable(aclose):
            try:
                await aclose()
            except Exception:  # noqa: BLE001 - best-effort stream cleanup
                logger.debug("Ignoring error while closing provider stream.")
