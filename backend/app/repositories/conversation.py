"""Conversation repository."""

from datetime import datetime, timezone
from typing import Optional, Sequence
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from backend.app.models.conversation import Conversation
from backend.app.schemas.conversation import ConversationCreate, ConversationUpdate


class ConversationRepository:
    """Repository handling database operations for conversations."""

    def __init__(self, session: Session):
        self.session = session

    def create(self, data: ConversationCreate) -> Conversation:
        """Create and persist a new conversation."""
        conv = Conversation(
            title=data.title or "New Conversation",
            profile_id=data.profile_id,
        )
        self.session.add(conv)
        self.session.flush()
        return conv

    def get_by_id(self, conversation_id: str, include_deleted: bool = False) -> Optional[Conversation]:
        """Fetch a single conversation by ID."""
        stmt = select(Conversation).where(Conversation.id == conversation_id)
        if not include_deleted:
            stmt = stmt.where(Conversation.deleted_at.is_(None))
        return self.session.scalar(stmt)

    def list_active(
        self,
        include_archived: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> Sequence[Conversation]:
        """List active non-deleted conversations ordered by pinned and recent activity."""
        stmt = select(Conversation).where(Conversation.deleted_at.is_(None))
        if not include_archived:
            stmt = stmt.where(Conversation.is_archived.is_(False))

        stmt = stmt.order_by(
            Conversation.is_pinned.desc(),
            Conversation.last_message_at.desc().nullslast(),
            Conversation.updated_at.desc(),
        ).limit(limit).offset(offset)

        return self.session.scalars(stmt).all()

    def update(self, conversation_id: str, data: ConversationUpdate) -> Optional[Conversation]:
        """Update conversation metadata."""
        conv = self.get_by_id(conversation_id)
        if conv is None:
            return None

        update_dict = data.model_dump(exclude_unset=True)
        if update_dict:
            for key, val in update_dict.items():
                setattr(conv, key, val)
            conv.updated_at = datetime.now(timezone.utc)
            self.session.flush()

        return conv

    def update_last_message_at(self, conversation_id: str, timestamp: Optional[datetime] = None) -> None:
        """Update the last_message_at timestamp on a conversation."""
        ts = timestamp or datetime.now(timezone.utc)
        self.session.execute(
            update(Conversation)
            .where(Conversation.id == conversation_id)
            .values(last_message_at=ts, updated_at=ts)
        )
        self.session.flush()

    def soft_delete(self, conversation_id: str) -> bool:
        """Soft-delete a conversation by recording deleted_at."""
        conv = self.get_by_id(conversation_id)
        if conv is None:
            return False

        conv.deleted_at = datetime.now(timezone.utc)
        self.session.flush()
        return True

    def hard_delete(self, conversation_id: str) -> bool:
        """Permanently delete a conversation and let foreign-key cascades remove children."""
        conv = self.get_by_id(conversation_id, include_deleted=True)
        if conv is None:
            return False

        self.session.delete(conv)
        self.session.flush()
        return True
