"""API v1 Messages & SSE Streaming Chat endpoint."""

import asyncio
from collections.abc import AsyncGenerator
import json
import logging
import time
from typing import Annotated
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.app.db.session import get_db, get_session_factory
from backend.app.repositories.conversation import ConversationRepository
from backend.app.repositories.message import MessageRepository
from backend.app.schemas.message import ChatRequest, MessageCreate, MessageResponse
from backend.app.services.inference_coordinator import (
    InferenceBusyError,
    InferenceCoordinator,
    get_inference_coordinator,
)
from backend.app.services.provider import (
    BaseLLMProvider,
    ProviderError,
    get_llm_provider,
)

logger = logging.getLogger("aira.api.messages")

router = APIRouter(prefix="/conversations/{conversation_id}/messages", tags=["messages"])


def _format_sse(event_type: str, data: dict) -> str:
    """Format SSE frame compliant with HTML5 EventSource specification."""
    payload = json.dumps(data, ensure_ascii=False)
    return f"event: {event_type}\ndata: {payload}\n\n"


@router.get("", response_model=list[MessageResponse])
def get_message_history(
    conversation_id: str,
    session: Annotated[Session, Depends(get_db)],
    limit: int = Query(100, ge=1, le=500, description="Message limit"),
    offset: int = Query(0, ge=0, description="Message offset"),
) -> list[MessageResponse]:
    """Retrieve chronological message history for a conversation."""
    conv_repo = ConversationRepository(session)
    conv = conv_repo.get_by_id(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found",
        )

    msg_repo = MessageRepository(session)
    messages = msg_repo.list_by_conversation(conversation_id, limit=limit, offset=offset)
    return [MessageResponse.model_validate(m) for m in messages]


@router.post("")
async def send_chat_message(
    conversation_id: str,
    payload: ChatRequest,
    raw_request: Request,
    session: Annotated[Session, Depends(get_db)],
    provider: Annotated[BaseLLMProvider, Depends(get_llm_provider)],
    coordinator: Annotated[InferenceCoordinator, Depends(get_inference_coordinator)],
):
    """Send user message and stream assistant response via Server-Sent Events (SSE).

    Lifecycle:
    1. Validate conversation exists and is not soft-deleted.
    2. Check idempotency on client_message_id.
    3. Persist and commit user message.
    4. Persist and commit assistant message with status='pending'.
    5. Return StreamingResponse (text/event-stream).
    6. Yield SSE events: start -> delta -> complete / error.
    7. Update conversation last_message_at.
    """
    conv_repo = ConversationRepository(session)
    conv = conv_repo.get_by_id(conversation_id)
    if conv is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Conversation '{conversation_id}' not found",
        )

    msg_repo = MessageRepository(session)

    # 1. Check idempotency: If client_message_id already exists, reject duplicate generation
    existing_user_msg = msg_repo.get_by_client_message_id(payload.client_message_id)
    if existing_user_msg is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": "Duplicate client_message_id",
                "message_id": existing_user_msg.id,
                "status": existing_user_msg.status,
            },
        )

    # 2. Persist user message and commit before contacting the AI provider!
    try:
        user_msg = msg_repo.create(
            conversation_id=conversation_id,
            data=MessageCreate(
                client_message_id=payload.client_message_id,
                role="user",
                content=payload.content,
                model=payload.model,
            ),
        )
        session.commit()
    except IntegrityError:
        session.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Message with this client_message_id was submitted concurrently",
        )

    # 3. Create pending assistant message and commit before streaming begins
    asst_msg = msg_repo.create(
        conversation_id=conversation_id,
        data=MessageCreate(
            role="assistant",
            content="",
            model=payload.model,
        ),
    )
    asst_msg.status = "pending"
    session.commit()
    assistant_msg_id = asst_msg.id

    # Retrieve recent history for context
    history_records = msg_repo.list_by_conversation(conversation_id, limit=20)
    history_payload = [
        {"role": m.role, "content": m.content}
        for m in history_records
        if m.id != asst_msg.id and m.content
    ]

    async def event_generator() -> AsyncGenerator[str, None]:
        # Generator uses dedicated session from factory so it manages its own transaction lifecycle
        session_factory = get_session_factory()
        full_content_acc = []
        start_time = time.time()
        final_status = "pending"
        finish_reason = None
        prompt_tokens = 0
        completion_tokens = 0
        persisted = False

        try:
            # Step A: Emit 'start' event with assistant message ID inside protected block
            yield _format_sse("start", {
                "assistant_message_id": assistant_msg_id,
                "conversation_id": conversation_id,
                "status": "streaming",
            })

            async with coordinator.acquire(task_name="llm", timeout=30.0):
                stream = provider.generate_stream(
                    prompt=payload.content,
                    conversation_history=history_payload,
                    model=payload.model,
                    temperature=payload.temperature or 0.7,
                )

                async for chunk in stream:
                    # Check if client disconnected / cancelled
                    if await raw_request.is_disconnected():
                        logger.info("Client disconnected during stream for message '%s'", assistant_msg_id)
                        final_status = "cancelled"
                        finish_reason = "cancelled"
                        break

                    if chunk.delta:
                        full_content_acc.append(chunk.delta)
                        yield _format_sse("delta", {
                            "delta": chunk.delta,
                            "assistant_message_id": assistant_msg_id,
                        })

                    if chunk.is_final:
                        final_status = "completed"
                        finish_reason = chunk.finish_reason or "stop"
                        prompt_tokens = chunk.prompt_tokens or 0
                        completion_tokens = chunk.completion_tokens or len(full_content_acc)

            if final_status != "cancelled":
                final_status = "completed"
                if not finish_reason:
                    finish_reason = "stop"

            duration_ms = round((time.time() - start_time) * 1000, 2)
            accumulated_text = "".join(full_content_acc)

            # Persist completed / cancelled state to database
            with session_factory() as db:
                m_repo = MessageRepository(db)
                c_repo = ConversationRepository(db)
                m_repo.update_status(
                    message_id=assistant_msg_id,
                    status=final_status,
                    content=accumulated_text,
                    finish_reason=finish_reason,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=duration_ms,
                )
                c_repo.update_last_message_at(conversation_id)
                db.commit()
            persisted = True

            if final_status == "completed":
                yield _format_sse("complete", {
                    "assistant_message_id": assistant_msg_id,
                    "content": accumulated_text,
                    "status": "completed",
                    "finish_reason": finish_reason,
                    "duration_ms": duration_ms,
                })

        except (GeneratorExit, asyncio.CancelledError):
            logger.info("Client disconnected / cancelled during stream for message '%s'", assistant_msg_id)
            if not persisted:
                duration_ms = round((time.time() - start_time) * 1000, 2)
                accumulated_text = "".join(full_content_acc)
                with session_factory() as db:
                    m_repo = MessageRepository(db)
                    c_repo = ConversationRepository(db)
                    m_repo.update_status(
                        message_id=assistant_msg_id,
                        status="cancelled",
                        content=accumulated_text,
                        finish_reason="cancelled",
                        latency_ms=duration_ms,
                    )
                    c_repo.update_last_message_at(conversation_id)
                    db.commit()
            raise

        except (ProviderError, Exception) as exc:
            duration_ms = round((time.time() - start_time) * 1000, 2)
            logger.error("Provider stream error for message '%s': %s", assistant_msg_id, exc)
            accumulated_text = "".join(full_content_acc)

            # Safely record failed status without leaving message pending
            with session_factory() as db:
                m_repo = MessageRepository(db)
                m_repo.update_status(
                    message_id=assistant_msg_id,
                    status="failed",
                    content=accumulated_text,
                    finish_reason="error",
                    latency_ms=duration_ms,
                )
                db.commit()

            # Emit sanitized error event
            yield _format_sse("error", {
                "assistant_message_id": assistant_msg_id,
                "error": "AI provider service error",
                "status": "failed",
            })

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
