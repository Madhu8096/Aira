"""Memory service for personal preferences, facts, and privacy-aware retention."""

from datetime import datetime, timezone
import logging
from typing import Optional, Sequence
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from backend.app.models.memory import Memory
from backend.app.schemas.memory import MemoryCreate, MemoryUpdate

logger = logging.getLogger("aira.services.memory")


class MemoryService:
    """Service managing memory units, category retrieval, and purge."""

    def __init__(self, session: Session):
        self.session = session

    def create_memory(self, data: MemoryCreate) -> Memory:
        """Create and persist a new memory item."""
        mem = Memory(
            conversation_id=data.conversation_id,
            category=data.category,
            content=data.content,
            importance_score=data.importance_score,
            expires_at=data.expires_at,
        )
        self.session.add(mem)
        self.session.flush()
        return mem

    def get_by_id(self, memory_id: str) -> Optional[Memory]:
        """Retrieve memory by ID."""
        return self.session.get(Memory, memory_id)

    def list_active_memories(
        self,
        category: Optional[str] = None,
        min_importance: float = 0.0,
        limit: int = 50,
    ) -> Sequence[Memory]:
        """List active and unexpired memories for prompt context injection."""
        now = datetime.now(timezone.utc)
        stmt = (
            select(Memory)
            .where(Memory.is_active.is_(True))
            .where((Memory.expires_at.is_(None)) | (Memory.expires_at > now))
            .where(Memory.importance_score >= min_importance)
        )
        if category:
            stmt = stmt.where(Memory.category == category)

        stmt = stmt.order_by(Memory.importance_score.desc(), Memory.created_at.desc()).limit(limit)
        return self.session.scalars(stmt).all()

    def touch_recall(self, memory_ids: list[str]) -> None:
        """Record last_recalled_at timestamp when memories are used."""
        now = datetime.now(timezone.utc)
        for mem_id in memory_ids:
            mem = self.get_by_id(mem_id)
            if mem:
                mem.last_recalled_at = now
        self.session.flush()

    def update_memory(self, memory_id: str, data: MemoryUpdate) -> Optional[Memory]:
        """Update memory properties."""
        mem = self.get_by_id(memory_id)
        if mem is None:
            return None

        update_dict = data.model_dump(exclude_unset=True)
        if update_dict:
            for key, val in update_dict.items():
                setattr(mem, key, val)
            mem.updated_at = datetime.now(timezone.utc)
            self.session.flush()

        return mem

    def delete_memory(self, memory_id: str) -> bool:
        """Permanently delete a memory record."""
        mem = self.get_by_id(memory_id)
        if mem is None:
            return False

        self.session.delete(mem)
        self.session.flush()
        return True

    def purge_all(self, category: Optional[str] = None) -> int:
        """Purge all memories, optionally filtered by category."""
        stmt = delete(Memory)
        if category:
            stmt = stmt.where(Memory.category == category)

        result = self.session.execute(stmt)
        self.session.flush()
        deleted_count = result.rowcount or 0
        logger.info("Purged %d memory records (category=%s)", deleted_count, category)
        return deleted_count
