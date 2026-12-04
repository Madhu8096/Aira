"""Custom SQLAlchemy types for Aira AI models."""

from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import DateTime, TypeDecorator


class UTCDateTime(TypeDecorator):
    """DateTime type that guarantees UTC timezone awareness on read and write.

    Converts incoming datetimes to UTC before storing as naive or ISO UTC in SQLite,
    and ensures loaded datetimes always have timezone.utc attached.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: Optional[datetime], dialect) -> Optional[datetime]:
        if value is None:
            return None
        if not isinstance(value, datetime):
            raise TypeError(f"Expected datetime object, got {type(value)}")
        if value.tzinfo is None:
            # Assume UTC if naive datetime passed
            value = value.replace(tzinfo=timezone.utc)
        else:
            value = value.astimezone(timezone.utc)
        return value

    def process_result_value(self, value: Optional[datetime], dialect) -> Optional[datetime]:
        if value is None:
            return None
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
