"""Setting model."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db.base import Base
from backend.app.models.types import UTCDateTime


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Setting(Base):
    """Persistent key-value setting."""

    __tablename__ = "settings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    value_type: Mapped[str] = mapped_column(
        String(20), nullable=False
    )  # string, int, float, bool, json
    category: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # general, provider, ui, privacy
    is_secret_ref: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=_utc_now, onupdate=_utc_now, nullable=False
    )
