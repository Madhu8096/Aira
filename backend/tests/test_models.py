"""Tests for domain models, constraints, cascades, and UTC handling."""

from datetime import datetime, timezone, timedelta
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker

from backend.app.db.base import Base
from backend.app.models.profile import AssistantProfile
from backend.app.models.conversation import Conversation
from backend.app.models.message import Message
from backend.app.models.attachment import Attachment
from backend.app.models.memory import Memory
from backend.app.models.task import Task
from backend.app.models.tool import ToolExecution
from backend.app.models.setting import Setting


@pytest.fixture
def memory_db():
    """Create in-memory SQLite engine with PRAGMA foreign_keys=ON and all models created."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    with engine.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        conn.commit()

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    yield Session, engine
    engine.dispose()


def test_utc_datetime_timezone_normalization(memory_db):
    """Verify UTCDateTime ensures timezone awareness and converts non-UTC to UTC."""
    Session, _ = memory_db
    with Session() as session:
        # Pass non-UTC datetime (e.g. IST +05:30)
        ist_tz = timezone(timedelta(hours=5, minutes=30))
        local_time = datetime(2026, 11, 28, 20, 0, 0, tzinfo=ist_tz)  # 14:30:00 UTC

        profile = AssistantProfile(
            name="Aira Assistant",
            system_prompt="You are Aira.",
            default_model="llama-3.2-3b",
            created_at=local_time,
        )
        session.add(profile)
        session.commit()
        session.refresh(profile)

        # Loaded datetime must be UTC
        assert profile.created_at.tzinfo == timezone.utc
        assert profile.created_at.hour == 14
        assert profile.created_at.minute == 30


def test_foreign_key_cascade_on_conversation_delete(memory_db):
    """Verify deleting a conversation cascades to delete messages and attachments."""
    Session, _ = memory_db
    with Session() as session:
        conv = Conversation(title="Test Session")
        session.add(conv)
        session.commit()

        msg = Message(
            conversation_id=conv.id,
            role="user",
            content="Hello Aira",
        )
        session.add(msg)
        session.commit()

        att = Attachment(
            message_id=msg.id,
            file_name="diagram.png",
            file_path="2026/11/diagram.png",
            file_type="image/png",
            file_size_bytes=1024,
            checksum_sha256="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        )
        tool = ToolExecution(
            message_id=msg.id,
            tool_name="web_search",
            input_arguments='{"query": "news"}',
            status="success",
            duration_ms=120.5,
        )
        session.add_all([att, tool])
        session.commit()

        # Delete conversation
        session.delete(conv)
        session.commit()

        # Child message, attachment, and tool execution must be cascaded
        assert session.scalar(select(Message).where(Message.id == msg.id)) is None
        assert session.scalar(select(Attachment).where(Attachment.id == att.id)) is None
        assert session.scalar(select(ToolExecution).where(ToolExecution.id == tool.id)) is None


def test_foreign_key_set_null_on_task_and_memory(memory_db):
    """Verify tasks and memories have conversation_id set to NULL when conversation deleted."""
    Session, _ = memory_db
    with Session() as session:
        conv = Conversation(title="Project Session")
        session.add(conv)
        session.commit()

        task = Task(
            conversation_id=conv.id,
            title="Review database schema",
        )
        mem = Memory(
            conversation_id=conv.id,
            category="preference",
            content="User prefers dark theme",
        )
        session.add_all([task, mem])
        session.commit()

        session.delete(conv)
        session.commit()

        # Task and Memory remain, conversation_id becomes None
        session.refresh(task)
        session.refresh(mem)
        assert task.conversation_id is None
        assert mem.conversation_id is None
        assert task.title == "Review database schema"
        assert mem.content == "User prefers dark theme"


def test_message_client_message_id_unique_constraint(memory_db):
    """Verify duplicate client_message_id raises IntegrityError for idempotency."""
    Session, _ = memory_db
    with Session() as session:
        conv = Conversation(title="Idempotency Test")
        session.add(conv)
        session.commit()

        msg1 = Message(
            conversation_id=conv.id,
            client_message_id="client_uuid_12345",
            role="user",
            content="First send",
        )
        session.add(msg1)
        session.commit()

        msg2 = Message(
            conversation_id=conv.id,
            client_message_id="client_uuid_12345",  # Duplicate ID
            role="user",
            content="Retry send",
        )
        session.add(msg2)
        with pytest.raises(IntegrityError):
            session.commit()


def test_settings_model_secret_ref(memory_db):
    """Verify settings model stores secret references and values."""
    Session, _ = memory_db
    with Session() as session:
        setting = Setting(
            key="provider.local.url",
            value="http://127.0.0.1:11434",
            value_type="string",
            category="provider",
            is_secret_ref=False,
        )
        secret_setting = Setting(
            key="provider.openai.key_ref",
            value="aira_sec_ref_999",
            value_type="string",
            category="provider",
            is_secret_ref=True,
        )
        session.add_all([setting, secret_setting])
        session.commit()

        s1 = session.get(Setting, "provider.local.url")
        s2 = session.get(Setting, "provider.openai.key_ref")
        assert s1.value == "http://127.0.0.1:11434"
        assert s1.is_secret_ref is False
        assert s2.value == "aira_sec_ref_999"
        assert s2.is_secret_ref is True
