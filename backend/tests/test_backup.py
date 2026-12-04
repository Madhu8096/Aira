"""Automated test suite for SQLite database backup engine."""

import os
from pathlib import Path
import sqlite3
import threading
import time
from typing import Generator
import pytest
from sqlalchemy import Column, Integer, String, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.app.db.backup import (
    DatabaseBackupError,
    create_database_backup,
    prune_old_backups,
    verify_backup_integrity,
)
from backend.app.db.init_db import init_db

BackupModelBase = declarative_base()
BackupModelBase.__test__ = False


class BackupItem(BackupModelBase):
    """Sample model for backup testing."""
    __tablename__ = "backup_test_items"
    __test__ = False

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(50), nullable=False)


@pytest.fixture
def file_db_engine(tmp_path: Path):
    """Provide a file-based SQLite database with foreign keys and WAL mode."""
    db_file = tmp_path / "source.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    engine = create_engine(
        db_url,
        connect_args={"check_same_thread": False, "timeout": 30.0},
    )
    init_db(engine)
    BackupModelBase.metadata.create_all(bind=engine)
    yield engine
    engine.dispose()


def test_backup_creation_success(file_db_engine, tmp_path: Path):
    """1. Successful backup creation: verify file creation, size, and return path."""
    backup_dir = tmp_path / "backups"
    backup_path = create_database_backup(destination_dir=backup_dir, engine=file_db_engine)

    assert backup_path.is_file()
    assert backup_path.parent == backup_dir
    assert backup_path.name.startswith("aira_backup_")
    assert backup_path.name.endswith(".db")
    assert backup_path.stat().st_size > 0


def test_backup_contains_committed_records(file_db_engine, tmp_path: Path):
    """2. Backup contains committed records verified by direct sqlite3 query."""
    Session = sessionmaker(bind=file_db_engine)
    with Session() as session:
        session.add(BackupItem(name="item_alpha"))
        session.add(BackupItem(name="item_beta"))
        session.commit()

    backup_dir = tmp_path / "backups"
    backup_path = create_database_backup(destination_dir=backup_dir, engine=file_db_engine)

    # Directly inspect backup SQLite database
    conn = sqlite3.connect(str(backup_path))
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM backup_test_items ORDER BY id ASC;")
    rows = cursor.fetchall()
    cursor.close()
    conn.close()

    assert rows == [("item_alpha",), ("item_beta",)]


def test_wal_mode_backup_integrity(file_db_engine, tmp_path: Path):
    """3. WAL-mode backup integrity check passes and database operates correctly."""
    # Write some records to create WAL entries
    Session = sessionmaker(bind=file_db_engine)
    with Session() as session:
        for i in range(10):
            session.add(BackupItem(name=f"wal_item_{i}"))
        session.commit()

    backup_dir = tmp_path / "backups"
    backup_path = create_database_backup(destination_dir=backup_dir, engine=file_db_engine)

    # Verify integrity using the utility
    assert verify_backup_integrity(backup_path) is True

    # Check directly using PRAGMA integrity_check
    conn = sqlite3.connect(f"file:{backup_path.resolve().as_posix()}?mode=ro", uri=True)
    cursor = conn.cursor()
    cursor.execute("PRAGMA integrity_check;")
    result = cursor.fetchall()
    cursor.close()
    conn.close()

    assert result == [("ok",)]


def test_backup_during_concurrent_writes(file_db_engine, tmp_path: Path):
    """4. Backup creation during concurrent writes does not crash or corrupt data.

    SQLite uses database-level locking for writers (one writer at a time), while WAL
    mode allows concurrent readers without blocking writers. The Online Backup API acts
    as a safe concurrent reader that copies pages and restarts modified pages seamlessly.
    """
    Session = sessionmaker(bind=file_db_engine)
    stop_writing = threading.Event()
    writer_errors: list[Exception] = []
    records_written = 0

    def background_writer():
        nonlocal records_written
        counter = 0
        while not stop_writing.is_set():
            try:
                with Session() as session:
                    session.add(BackupItem(name=f"concurrent_{counter}"))
                    session.commit()
                counter += 1
                time.sleep(0.005)
            except Exception as exc:
                writer_errors.append(exc)
        records_written = counter

    writer_thread = threading.Thread(target=background_writer, daemon=True)
    writer_thread.start()

    # Allow a few writes before initiating backup
    time.sleep(0.02)

    backup_dir = tmp_path / "backups"
    try:
        backup_path = create_database_backup(destination_dir=backup_dir, engine=file_db_engine)
    finally:
        stop_writing.set()
        writer_thread.join(timeout=5.0)

    assert len(writer_errors) == 0
    assert backup_path.is_file()
    assert verify_backup_integrity(backup_path) is True

    # Backup must contain at least 1 record written before or during copy
    conn = sqlite3.connect(str(backup_path))
    cursor = conn.cursor()
    cursor.execute("SELECT count(*) FROM backup_test_items;")
    count = cursor.fetchone()[0]
    cursor.close()
    conn.close()

    assert count > 0


def test_corrupt_backup_detection_and_cleanup(file_db_engine, tmp_path: Path, monkeypatch):
    """5. Corrupt backup detection: unlinks file and raises DatabaseBackupError."""
    backup_dir = tmp_path / "backups"

    # Simulate integrity check failure
    def fake_verify_integrity(path: Path) -> bool:
        return False

    monkeypatch.setattr("backend.app.db.backup.verify_backup_integrity", fake_verify_integrity)

    with pytest.raises(DatabaseBackupError, match="Integrity check failed"):
        create_database_backup(destination_dir=backup_dir, engine=file_db_engine, filename="corrupt.db")

    # The corrupted file must have been unlinked
    corrupt_file = backup_dir / "corrupt.db"
    assert not corrupt_file.exists()


def test_backup_retention_limit(file_db_engine, tmp_path: Path):
    """6. Backup retention limit: retains only max_retained newest backups."""
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)

    # Create 5 distinct backups with max_retained=3
    created_paths = []
    for i in range(5):
        fname = f"aira_backup_{i:02d}.db"
        p = create_database_backup(
            destination_dir=backup_dir,
            engine=file_db_engine,
            filename=fname,
            max_retained=3,
        )
        created_paths.append(p)
        # Ensure distinct mtime
        time.sleep(0.01)

    remaining_files = sorted(
        [p.name for p in backup_dir.iterdir() if p.name.startswith("aira_backup_") and p.name.endswith(".db")]
    )

    # Exactly 3 newest must remain (02, 03, 04)
    assert len(remaining_files) == 3
    assert remaining_files == ["aira_backup_02.db", "aira_backup_03.db", "aira_backup_04.db"]

    # Verify prune_old_backups validation
    with pytest.raises(ValueError, match="max_retained must be >= 1"):
        prune_old_backups(backup_dir, max_retained=0)


def test_automatic_backup_directory_creation(file_db_engine, tmp_path: Path):
    """7. Backup directory creation: nested non-existent directory is created."""
    deep_dir = tmp_path / "nested" / "deeply" / "backups"
    assert not deep_dir.exists()

    backup_path = create_database_backup(destination_dir=deep_dir, engine=file_db_engine)
    assert deep_dir.is_dir()
    assert backup_path.is_file()
    assert backup_path.parent == deep_dir


def test_connection_cleanup_after_backup(file_db_engine, tmp_path: Path):
    """8. Connection cleanup: ensure connections are released so files can be deleted on Windows."""
    backup_dir = tmp_path / "backups"
    backup_path = create_database_backup(destination_dir=backup_dir, engine=file_db_engine)

    # If any handle was leaked, Windows raises PermissionError when unlinking
    try:
        backup_path.unlink()
    except PermissionError as exc:
        pytest.fail(f"Connection leak detected! Unable to delete backup file on Windows: {exc}")


def test_in_memory_database_backup(tmp_path: Path):
    """9. In-memory database behavior: backs up an in-memory SQLite database to disk."""
    mem_engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    init_db(mem_engine)
    BackupModelBase.metadata.create_all(bind=mem_engine)

    Session = sessionmaker(bind=mem_engine)
    with Session() as session:
        session.add(BackupItem(name="memory_item"))
        session.commit()

    backup_dir = tmp_path / "mem_backups"
    backup_path = create_database_backup(destination_dir=backup_dir, engine=mem_engine)

    assert backup_path.is_file()
    assert verify_backup_integrity(backup_path) is True

    # Query backup to verify in-memory content was transferred
    conn = sqlite3.connect(str(backup_path))
    cursor = conn.cursor()
    cursor.execute("SELECT name FROM backup_test_items;")
    row = cursor.fetchone()
    cursor.close()
    conn.close()

    assert row == ("memory_item",)
    mem_engine.dispose()
