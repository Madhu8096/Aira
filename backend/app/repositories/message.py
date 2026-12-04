"""Message repository."""

from datetime import datetime, timezone
from typing import Optional, Sequence
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.models.message import Message
from backend.app.schemas.message import MessageCreate


class MessageRepository:
    """Repository handling database operations for messages."""

    def __init__(self, session: Session):
        self.session = session

    def create(self, conversation_id: str, data: MessageCreate) -> Message:
        """Create and persist a new message with idempotency on client_message_id."""
        if data.client_message_id:
            existing = self.get_by_client_message_id(data.client_message_id)
            if existing is not None:
                return existing

        msg = Message(
            conversation_id=conversation_id,
            parent_id=data.parent_id,
            client_message_id=data.client_message_id,
            role=data.role,
            content=data.content,
            status="completed" if data.role != "assistant" else "pending",
            model=data.model,
        )
        self.session.add(msg)
        self.session.flush()
        return msg

    def get_by_id(self, message_id: str) -> Optional[Message]:
        """Fetch a single message by ID."""
        return self.session.get(Message, message_id)

    def get_by_client_message_id(self, client_message_id: str) -> Optional[Message]:
        """Fetch message by client_message_id for idempotency checks."""
        stmt = select(Message).where(Message.client_message_id == client_message_id)
        return self.session.scalar(stmt)

    def list_by_conversation(
        self,
        conversation_id: str,
        limit: int = 100,
        offset: int = 0,
    ) -> Sequence[Message]:
        """List messages in chronological order for a conversation."""
        stmt = (
            select(Message)
            .where(Message.conversation_id == conversation_id)
            .order_by(Message.created_at.asc())
            .limit(limit)
            .offset(offset)
        )
        return self.session.scalars(stmt).all()

    def update_status(
        self,
        message_id: str,
        status: str,
        content: Optional[str] = None,
        finish_reason: Optional[str] = None,
        prompt_tokens: Optional[int] = None,
        completion_tokens: Optional[int] = None,
        latency_ms: Optional[float] = None,
    ) -> Optional[Message]:
        """Update streaming generation outcome on an assistant message."""
        msg = self.get_by_id(message_id)
        if msg is None:
            return None

        msg.status = status
        if content is not None:
            msg.content = content
        if finish_reason is not None:
            msg.finish_reason = finish_reason
        if prompt_tokens is not None:
            msg.prompt_tokens = prompt_tokens
        if completion_tokens is not None:
            msg.completion_tokens = completion_tokens
        if latency_ms is not None:
            msg.latency_ms = latency_ms

        msg.updated_at = datetime.now(timezone.utc)
        self.session.flush()
        return msg

    def delete(self, message_id: str) -> bool:
        """Delete an individual message."""
        msg = self.get_by_id(message_id)
        if msg is None:
            return False

        self.session.delete(msg)
        self.session.flush()
        return True
