"""Tool execution log model."""

from datetime import datetime, timezone
import uuid
from sqlalchemy import Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.db.base import Base
from backend.app.models.types import UTCDateTime


def _generate_uuid() -> str:
    return uuid.uuid4().hex


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class ToolExecution(Base):
    """Audit record of a tool executed by the assistant."""

    __tablename__ = "tool_executions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_generate_uuid)
    message_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("messages.id", ondelete="CASCADE"),
        nullable=False,
    )
    tool_name: Mapped[str] = mapped_column(String(100), nullable=False)
    input_arguments: Mapped[str] = mapped_column(Text, nullable=False)  # JSON serialized
    output_result: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # success, error, timeout, rejected
    duration_ms: Mapped[float] = mapped_column(Float, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    executed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=_utc_now, nullable=False)

    __table_args__ = (
        Index("idx_tool_exec_message", "message_id"),
        Index("idx_tool_exec_name_status", "tool_name", "status"),
    )

    message: Mapped["Message"] = relationship("Message", back_populates="tool_executions")
