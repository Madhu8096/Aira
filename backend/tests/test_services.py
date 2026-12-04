"""Tests for repositories, services, schemas, and security controls."""

from datetime import datetime, timezone, timedelta
from pathlib import Path
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from backend.app.db.base import Base
from backend.app.schemas.conversation import ConversationCreate, ConversationUpdate
from backend.app.schemas.message import MessageCreate
from backend.app.schemas.memory import MemoryCreate, MemoryUpdate
from backend.app.repositories.conversation import ConversationRepository
from backend.app.repositories.message import MessageRepository
from backend.app.services.secrets import SecretsService, SecretsServiceError
from backend.app.services.attachment import AttachmentService, AttachmentServiceError
from backend.app.services.memory import MemoryService


@pytest.fixture
def db_session():
    """Create in-memory SQLite database session."""
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    with engine.connect() as conn:
        conn.execute(text("PRAGMA foreign_keys=ON"))
        conn.commit()

    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    session = Session()

    yield session

    session.close()
    engine.dispose()


def test_conversation_repository_crud_and_soft_delete(db_session):
    """Verify conversation creation, retrieval, listing, update, and soft deletion."""
    repo = ConversationRepository(db_session)

    # 1. Create
    conv = repo.create(ConversationCreate(title="Chat Session 1"))
    db_session.commit()
    assert conv.id is not None
    assert conv.title == "Chat Session 1"

    # 2. Get by ID
    fetched = repo.get_by_id(conv.id)
    assert fetched is not None
    assert fetched.id == conv.id

    # 3. Update
    updated = repo.update(conv.id, ConversationUpdate(title="Renamed Session", is_pinned=True))
    db_session.commit()
    assert updated.title == "Renamed Session"
    assert updated.is_pinned is True

    # 4. List active
    active = repo.list_active()
    assert len(active) == 1
    assert active[0].id == conv.id

    # 5. Soft delete
    deleted = repo.soft_delete(conv.id)
    db_session.commit()
    assert deleted is True
    assert repo.get_by_id(conv.id) is None  # Excluded by default
    assert repo.get_by_id(conv.id, include_deleted=True) is not None  # Retrievable
    assert len(repo.list_active()) == 0


def test_message_repository_idempotency_and_status_update(db_session):
    """Verify message idempotency via client_message_id and status progression."""
    conv_repo = ConversationRepository(db_session)
    msg_repo = MessageRepository(db_session)

    conv = conv_repo.create(ConversationCreate(title="Idempotency Test"))
    db_session.commit()

    # 1. Send first message
    msg1 = msg_repo.create(
        conv.id,
        MessageCreate(
            client_message_id="client_uuid_abc",
            role="user",
            content="Hello AI",
        ),
    )
    db_session.commit()
    assert msg1.id is not None
    assert msg1.status == "completed"

    # 2. Retry sending identical message with same client_message_id
    msg2 = msg_repo.create(
        conv.id,
        MessageCreate(
            client_message_id="client_uuid_abc",
            role="user",
            content="Hello AI",
        ),
    )
    db_session.commit()
    # Must return the existing record without creating a duplicate
    assert msg2.id == msg1.id

    messages = msg_repo.list_by_conversation(conv.id)
    assert len(messages) == 1

    # 3. Create assistant message and update status
    asst_msg = msg_repo.create(
        conv.id,
        MessageCreate(role="assistant", content="Thinking..."),
    )
    db_session.commit()
    assert asst_msg.status == "pending"

    updated = msg_repo.update_status(
        asst_msg.id,
        status="completed",
        content="Here is your answer.",
        finish_reason="stop",
        prompt_tokens=15,
        completion_tokens=25,
        latency_ms=350.2,
    )
    db_session.commit()
    assert updated.status == "completed"
    assert updated.content == "Here is your answer."
    assert updated.completion_tokens == 25


def test_secrets_service_mocked_keyring(monkeypatch):
    """Verify SecretsService stores opaque references and retrieves from keyring."""
    fake_vault: dict[tuple[str, str], str] = {}

    def mock_set_password(service, username, password):
        fake_vault[(service, username)] = password

    def mock_get_password(service, username):
        return fake_vault.get((service, username))

    def mock_delete_password(service, username):
        if (service, username) in fake_vault:
            del fake_vault[(service, username)]

    monkeypatch.setattr("keyring.set_password", mock_set_password)
    monkeypatch.setattr("keyring.get_password", mock_get_password)
    monkeypatch.setattr("keyring.delete_password", mock_delete_password)

    secrets_svc = SecretsService(service_name="AiraAI_Test_Vault")

    # Store secret
    ref = secrets_svc.store_secret("sk-super-secret-key-12345")
    assert ref.startswith("aira_sec_")
    assert "sk-super-secret" not in ref  # Reference must be opaque

    # Retrieve secret
    retrieved = secrets_svc.get_secret(ref)
    assert retrieved == "sk-super-secret-key-12345"

    # Delete secret
    deleted = secrets_svc.delete_secret(ref)
    assert deleted is True
    assert secrets_svc.get_secret(ref) is None


def test_attachment_service_upload_validation_and_cleanup(db_session, tmp_path: Path):
    """Verify attachment upload, size/mime validation, SHA-256 calculation, and physical deletion."""
    conv_repo = ConversationRepository(db_session)
    msg_repo = MessageRepository(db_session)

    conv = conv_repo.create(ConversationCreate(title="Attachment Test"))
    msg = msg_repo.create(conv.id, MessageCreate(role="user", content="Here is my document"))
    db_session.commit()

    att_svc = AttachmentService(db_session, base_dir=tmp_path / "attachments")

    # 1. Rejection of unpermitted MIME type
    with pytest.raises(AttachmentServiceError, match="Unsupported MIME type"):
        att_svc.save_attachment(
            message_id=msg.id,
            file_name="malware.exe",
            content_bytes=b"MZ...",
            mime_type="application/x-msdownload",
        )

    # 2. Rejection of empty content
    with pytest.raises(AttachmentServiceError, match="cannot be empty"):
        att_svc.save_attachment(
            message_id=msg.id,
            file_name="empty.txt",
            content_bytes=b"",
            mime_type="text/plain",
        )

    # 3. Successful upload
    content = b"Sample text file content for checksum verification"
    att = att_svc.save_attachment(
        message_id=msg.id,
        file_name="notes.txt",
        content_bytes=content,
        mime_type="text/plain",
    )
    db_session.commit()

    assert att.id is not None
    assert att.file_name == "notes.txt"
    assert att.file_size_bytes == len(content)
    # Checksum verification
    import hashlib
    assert att.checksum_sha256 == hashlib.sha256(content).hexdigest()

    # Verify physical file existence
    saved_file = att_svc.base_dir / att.file_path
    assert saved_file.is_file()
    assert saved_file.read_bytes() == content

    # 4. Physical deletion
    deleted = att_svc.delete_attachment(att.id)
    db_session.commit()
    assert deleted is True
    assert not saved_file.exists()


def test_attachment_service_orphan_cleanup(db_session, tmp_path: Path):
    """Verify unreferenced attachment files older than threshold are cleaned up."""
    att_dir = tmp_path / "attachments"
    att_dir.mkdir(parents=True, exist_ok=True)
    att_svc = AttachmentService(db_session, base_dir=att_dir)

    # Create an orphan file on disk
    orphan_file = att_dir / "2026" / "11" / "orphan_test.txt"
    orphan_file.parent.mkdir(parents=True, exist_ok=True)
    orphan_file.write_text("abandoned content", encoding="utf-8")

    # Backdate mtime by 48 hours
    import os, time
    old_time = time.time() - (48 * 3600)
    os.utime(orphan_file, (old_time, old_time))

    unlinked = att_svc.cleanup_orphaned_files(max_age_hours=24)
    assert len(unlinked) == 1
    assert not orphan_file.exists()


def test_memory_service_lifecycle_filtering_and_purge(db_session):
    """Verify memory creation, expiration filtering, importance ranking, and purge."""
    mem_svc = MemoryService(db_session)
    now = datetime.now(timezone.utc)

    # 1. Active unexpired memory
    mem1 = mem_svc.create_memory(
        MemoryCreate(
            category="preference",
            content="User prefers Python",
            importance_score=8.5,
        )
    )

    # 2. Expired memory
    mem2 = mem_svc.create_memory(
        MemoryCreate(
            category="preference",
            content="Temporary discount code",
            importance_score=5.0,
            expires_at=now - timedelta(days=1),  # Expired yesterday
        )
    )

    # 3. Low importance memory
    mem3 = mem_svc.create_memory(
        MemoryCreate(
            category="fact",
            content="Trivial fact",
            importance_score=1.0,
        )
    )
    db_session.commit()

    # Active memories must exclude expired mem2
    active = mem_svc.list_active_memories()
    active_ids = [m.id for m in active]
    assert mem1.id in active_ids
    assert mem2.id not in active_ids  # Filtered out because it is expired
    assert mem3.id in active_ids

    # Filter by min_importance >= 5.0
    high_prio = mem_svc.list_active_memories(min_importance=5.0)
    assert len(high_prio) == 1
    assert high_prio[0].id == mem1.id

    # Touch recall
    mem_svc.touch_recall([mem1.id])
    db_session.commit()
    refreshed_mem1 = mem_svc.get_by_id(mem1.id)
    assert refreshed_mem1.last_recalled_at is not None

    # Purge all memories in category 'fact'
    mem3_id = mem3.id
    purged = mem_svc.purge_all(category="fact")
    db_session.commit()
    assert purged == 1
    assert mem_svc.get_by_id(mem3_id) is None
    assert mem_svc.get_by_id(mem1.id) is not None
