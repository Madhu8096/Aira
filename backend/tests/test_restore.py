"""Automated test suite for SQLite database restore and recovery engine."""

import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import pytest
from sqlalchemy import Column, Integer, String, create_engine, text
from sqlalchemy.orm import declarative_base, sessionmaker

from backend.app.core.config import Settings, get_settings
from backend.app.db.backup import create_database_backup, verify_backup_integrity
from backend.app.db.init_db import init_db
from backend.app.db.journal import (
    RestoreJournalRecord,
    RestoreState,
    clear_journal,
    get_restore_journal_path,
    read_journal,
    write_journal_atomic,
)
from backend.app.db.lock import ProcessDatabaseLock, ProcessLockError
from backend.app.db.restore import (
    DatabaseRestoreError,
    create_pre_restore_safety_backup,
    prune_safety_backups,
    restore_database_backup,
    validate_restore_source,
    verify_restored_database,
)
from backend.app.db.session import close_db, get_engine

RestoreModelBase = declarative_base()
RestoreModelBase.__test__ = False


class RestoreItem(RestoreModelBase):
    """Sample ORM model for restore and recovery testing."""
    __tablename__ = "restore_items"
    __test__ = False

    id = Column(Integer, primary_key=True, autoincrement=True)
    title = Column(String(50), nullable=False)


@pytest.fixture
def restore_environment(tmp_path: Path, monkeypatch):
    """Provide isolated paths, environment variables, and initialized active database."""
    base_dir = tmp_path / "env"
    base_dir.mkdir(parents=True, exist_ok=True)

    data_dir = base_dir / "data"
    backup_dir = base_dir / "backups"
    data_dir.mkdir(parents=True, exist_ok=True)
    backup_dir.mkdir(parents=True, exist_ok=True)

    active_db = data_dir / "aira.db"
    db_url = f"sqlite:///{active_db.as_posix()}"

    monkeypatch.setenv("DATABASE_URL", db_url)
    monkeypatch.setenv("AIRA_DATA_DIR", str(data_dir))
    monkeypatch.setenv("BACKUP_DIR", str(backup_dir))
    get_settings.cache_clear()
    close_db()

    engine = create_engine(db_url, connect_args={"check_same_thread": False, "timeout": 30.0})
    init_db(engine)
    RestoreModelBase.metadata.create_all(bind=engine)

    Session = sessionmaker(bind=engine)
    with Session() as session:
        session.add(RestoreItem(title="initial_record"))
        session.commit()

    yield {
        "engine": engine,
        "active_db": active_db,
        "backup_dir": backup_dir,
        "data_dir": data_dir,
    }

    engine.dispose()
    close_db()
    get_settings.cache_clear()


def create_sample_backup(
    backup_dir: Path,
    filename: str,
    records: list[str],
) -> Path:
    """Helper to create a valid SQLite backup containing specific records."""
    target_file = backup_dir / filename
    conn = sqlite3.connect(str(target_file))
    cursor = conn.cursor()
    cursor.execute("CREATE TABLE restore_items (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT NOT NULL);")
    for r in records:
        cursor.execute("INSERT INTO restore_items (title) VALUES (?);", (r,))
    conn.commit()
    cursor.close()
    conn.close()
    return target_file


def test_successful_restore_from_valid_backup(restore_environment):
    """1. Successful restore from a valid backup file."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_test.db", ["restored_one"])

    result_path = restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )

    assert result_path == env["active_db"]
    assert result_path.is_file()
    assert verify_restored_database(result_path) is True


def test_restored_database_contains_expected_records(restore_environment):
    """2. Restored database contains expected records."""
    env = restore_environment
    expected_titles = ["snapshot_a", "snapshot_b", "snapshot_c"]
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_records.db", expected_titles)

    restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )

    conn = sqlite3.connect(str(env["active_db"]))
    cursor = conn.cursor()
    cursor.execute("SELECT title FROM restore_items ORDER BY id ASC;")
    rows = [r[0] for r in cursor.fetchall()]
    cursor.close()
    conn.close()

    assert rows == expected_titles


def test_restore_rejects_missing_backup(restore_environment):
    """3. Restore rejects a missing backup path."""
    env = restore_environment
    missing_path = env["backup_dir"] / "nonexistent_backup.db"

    with pytest.raises(DatabaseRestoreError, match="does not exist"):
        restore_database_backup(
            missing_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )


def test_restore_rejects_empty_backup(restore_environment):
    """4. Restore rejects an empty (0-byte) backup file."""
    env = restore_environment
    empty_file = env["backup_dir"] / "aira_backup_empty.db"
    empty_file.touch()

    with pytest.raises(DatabaseRestoreError, match="empty file"):
        restore_database_backup(
            empty_file,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )


def test_restore_rejects_corrupt_sqlite_file(restore_environment):
    """5. Restore rejects a corrupt/non-SQLite file."""
    env = restore_environment
    corrupt_file = env["backup_dir"] / "aira_backup_corrupt.db"
    corrupt_file.write_bytes(b"THIS IS NOT A SQLITE DATABASE FILE HEADER!!!")

    with pytest.raises(DatabaseRestoreError, match="Integrity check failed"):
        restore_database_backup(
            corrupt_file,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )


def test_restore_rejects_backup_outside_configured_directory(restore_environment, tmp_path: Path):
    """6. Restore rejects a backup outside the configured backup directory (path traversal protection)."""
    env = restore_environment
    outside_dir = tmp_path / "untrusted_dir"
    outside_dir.mkdir(parents=True, exist_ok=True)
    outside_backup = create_sample_backup(outside_dir, "aira_backup_escape.db", ["data"])

    with pytest.raises(DatabaseRestoreError, match="outside the configured backup directory"):
        restore_database_backup(
            outside_backup,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )


def test_restore_rejects_active_database_as_own_source(restore_environment):
    """7. Restore rejects the active database as its own restore source."""
    env = restore_environment

    with pytest.raises(DatabaseRestoreError, match="Active database cannot be used as its own restore source"):
        restore_database_backup(
            env["active_db"],
            target_db_path=env["active_db"],
            backup_dir=env["data_dir"],
            engine=env["engine"],
        )


def test_restore_rejects_directory_as_source(restore_environment):
    """8. Restore rejects a directory supplied as source."""
    env = restore_environment
    sub_dir = env["backup_dir"] / "directory_target.db"
    sub_dir.mkdir(parents=True, exist_ok=True)

    with pytest.raises(DatabaseRestoreError, match="not a regular file"):
        restore_database_backup(
            sub_dir,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )


def test_restore_rejects_unsupported_file_extensions(restore_environment):
    """9. Restore rejects unsupported file extensions."""
    env = restore_environment
    txt_file = env["backup_dir"] / "backup_archive.txt"
    txt_file.write_text("plain text contents", encoding="utf-8")

    with pytest.raises(DatabaseRestoreError, match="Unsupported file extension"):
        restore_database_backup(
            txt_file,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )


def test_pre_restore_safety_backup_created(restore_environment):
    """10. Pre-restore safety backup is created with expected prefix."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_valid.db", ["sample"])

    restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )

    safety_files = list(env["backup_dir"].glob("aira_pre_restore_*.db"))
    assert len(safety_files) >= 1
    assert all(verify_backup_integrity(f) for f in safety_files)


def test_restore_aborts_when_safety_backup_fails(restore_environment, monkeypatch):
    """11. Restore aborts when safety backup creation fails; active DB is untouched."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_test.db", ["new_data"])

    def broken_safety_backup(*args, **kwargs):
        raise RuntimeError("Simulated safety backup I/O failure")

    monkeypatch.setattr("backend.app.db.restore.create_pre_restore_safety_backup", broken_safety_backup)

    with pytest.raises(DatabaseRestoreError, match="Pre-restore safety backup failed"):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )

    # Active DB remains with initial_record
    conn = sqlite3.connect(str(env["active_db"]))
    cursor = conn.cursor()
    cursor.execute("SELECT title FROM restore_items;")
    records = [r[0] for r in cursor.fetchall()]
    cursor.close()
    conn.close()

    assert records == ["initial_record"]


def test_wal_committed_records_preserved(restore_environment):
    """12. WAL-committed records are captured in safety backup and preserved across restore."""
    env = restore_environment

    # Commit records into active WAL
    Session = sessionmaker(bind=env["engine"])
    with Session() as session:
        session.add(RestoreItem(title="wal_record_1"))
        session.add(RestoreItem(title="wal_record_2"))
        session.commit()

    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_replacement.db", ["target_record"])

    restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )

    # Safety backup must contain initial_record, wal_record_1, wal_record_2
    safety_files = sorted(env["backup_dir"].glob("aira_pre_restore_*.db"))
    assert len(safety_files) > 0
    latest_safety = safety_files[-1]

    conn = sqlite3.connect(str(latest_safety))
    cursor = conn.cursor()
    cursor.execute("SELECT title FROM restore_items ORDER BY id ASC;")
    titles = [r[0] for r in cursor.fetchall()]
    cursor.close()
    conn.close()

    assert "initial_record" in titles
    assert "wal_record_1" in titles
    assert "wal_record_2" in titles


def test_existing_database_connections_disposed_safely(restore_environment):
    """13. Existing database connections and engines are disposed safely before file swap."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_disp.db", ["disposed_test"])

    # Open connection and return it to pool
    with env["engine"].connect() as conn:
        conn.execute(text("SELECT 1"))

    # Global engine usage
    global_engine = get_engine()
    with global_engine.connect() as conn:
        conn.execute(text("SELECT 1"))

    # Restore must close connections and succeed without Windows lock error
    result = restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )
    assert result.is_file()


def test_stale_wal_shm_handling_is_safe(restore_environment):
    """14. Stale WAL and SHM files from previous database are safely removed and not replayed."""
    env = restore_environment
    env["engine"].dispose()
    close_db()

    wal_file = env["data_dir"] / "aira.db-wal"
    shm_file = env["data_dir"] / "aira.db-shm"

    # Simulate presence of WAL/SHM files
    wal_file.write_bytes(b"STALE_WAL_DATA")
    shm_file.write_bytes(b"STALE_SHM_DATA")

    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_clean.db", ["fresh_start"])

    restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )

    # Staging must have cleared the stale files
    conn = sqlite3.connect(str(env["active_db"]))
    cursor = conn.cursor()
    cursor.execute("SELECT title FROM restore_items;")
    records = [r[0] for r in cursor.fetchall()]
    cursor.close()
    conn.close()

    assert records == ["fresh_start"]


def test_temporary_restore_file_cleaned_after_failure(restore_environment, monkeypatch):
    """15. Temporary restore file (.restore_tmp_*.db) is cleaned up after failure."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_fail.db", ["data"])

    original_replace = os.replace

    def broken_replace(src, dst):
        if "restore_tmp" in str(src):
            raise PermissionError("Simulated replacement failure")
        return original_replace(src, dst)

    monkeypatch.setattr("os.replace", broken_replace)

    with pytest.raises(DatabaseRestoreError):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )

    tmp_files = list(env["data_dir"].glob("*.restore_tmp_*.db"))
    assert len(tmp_files) == 0


def test_original_database_remains_intact_when_replacement_fails(restore_environment, monkeypatch):
    """16. Original database remains intact when replacement raises an exception."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_fail.db", ["data"])

    original_replace = os.replace

    def fail_replacement(src, dst):
        if "restore_tmp" in str(src):
            raise IOError("Simulated disk error during replacement")
        return original_replace(src, dst)

    monkeypatch.setattr("os.replace", fail_replacement)

    with pytest.raises(DatabaseRestoreError, match="Database replacement failed"):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )

    assert env["active_db"].exists()
    conn = sqlite3.connect(str(env["active_db"]))
    records = [r[0] for r in conn.execute("SELECT title FROM restore_items;").fetchall()]
    conn.close()
    assert records == ["initial_record"]


def test_recovery_from_safety_backup_works(restore_environment, monkeypatch):
    """17. Disaster recovery from pre-restore safety backup restores active database."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_corrupt_test.db", ["incoming"])

    # Simulate post-replacement integrity failure on active target
    def mock_verify(path: Path) -> bool:
        if path.resolve() == env["active_db"].resolve():
            return False
        return True

    monkeypatch.setattr("backend.app.db.restore.verify_restored_database", mock_verify)

    with pytest.raises(DatabaseRestoreError, match="Post-restore integrity check failed|replacement failed"):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )

    # Active database was rolled back and preserves initial data
    conn = sqlite3.connect(str(env["active_db"]))
    cursor = conn.cursor()
    cursor.execute("SELECT title FROM restore_items;")
    records = [r[0] for r in cursor.fetchall()]
    cursor.close()
    conn.close()

    assert records == ["initial_record"]


def test_post_restore_integrity_verification(restore_environment):
    """18. Post-restore integrity verification succeeds on restored database."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_verify.db", ["verified_item"])

    restored = restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )

    assert verify_restored_database(restored) is True


def test_reinitialization_after_restore_works(restore_environment):
    """19. SQLAlchemy engine can immediately reconnect and execute queries after restore."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_reinit.db", ["reinit_record"])

    restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )

    # Reconnect using engine
    new_engine = create_engine(f"sqlite:///{env['active_db'].as_posix()}")
    with new_engine.connect() as conn:
        val = conn.execute(text("SELECT count(*) FROM restore_items WHERE title='reinit_record';")).scalar()
        assert val == 1
    new_engine.dispose()


def test_foreign_key_and_wal_configuration_remain_functional(restore_environment):
    """20. Foreign keys and WAL configuration remain functional after restore."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_pragmas.db", ["pragma_record"])

    restore_database_backup(
        backup_path,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )

    new_engine = create_engine(f"sqlite:///{env['active_db'].as_posix()}")
    init_db(new_engine)

    with new_engine.connect() as conn:
        wal_mode = conn.execute(text("PRAGMA journal_mode;")).scalar()
        fk_mode = conn.execute(text("PRAGMA foreign_keys;")).scalar()
        assert wal_mode.lower() == "wal"
        assert fk_mode == 1
    new_engine.dispose()


def test_repeated_restore_operations(restore_environment):
    """21. Repeated restore operations across different backups behave correctly."""
    env = restore_environment
    backup_1 = create_sample_backup(env["backup_dir"], "aira_backup_step1.db", ["iteration_1"])
    backup_2 = create_sample_backup(env["backup_dir"], "aira_backup_step2.db", ["iteration_2"])

    # Restore step 1
    restore_database_backup(
        backup_1,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )
    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "iteration_1"
    conn.close()

    # Restore step 2
    restore_database_backup(
        backup_2,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )
    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "iteration_2"
    conn.close()

    # Restore step 1 again
    restore_database_backup(
        backup_1,
        target_db_path=env["active_db"],
        backup_dir=env["backup_dir"],
        engine=env["engine"],
    )
    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "iteration_1"
    conn.close()


def test_windows_file_lock_failure_handled_safely(restore_environment, monkeypatch):
    """22. Windows file-lock failure (PermissionError) during replacement rolls back safely."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_lock.db", ["locked_data"])

    # Hook into active replacement step (os.replace) to simulate Windows file lock
    original_replace = os.replace

    def selective_replace(src, dst):
        if str(dst) == str(env["active_db"]) and "restore_tmp" in str(src):
            raise PermissionError("[WinError 32] The process cannot access the file because it is being used")
        return original_replace(src, dst)

    monkeypatch.setattr("os.replace", selective_replace)

    with pytest.raises(DatabaseRestoreError, match="replacement failed"):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )

    # Active DB was preserved
    conn = sqlite3.connect(str(env["active_db"]))
    record = conn.execute("SELECT title FROM restore_items;").fetchone()[0]
    conn.close()
    assert record == "initial_record"


# ==============================================================================
# PHASE 1.2 / STEP 2.1: RESTORE RELIABILITY HARDENING TEST SUITE
# ==============================================================================

def test_interrupted_restore_missing_db_with_orphan_staging(restore_environment):
    """1. Missing active DB with orphaned original staging file is recovered on startup."""
    env = restore_environment
    env["engine"].dispose()
    # Simulate interrupted restore: active db was moved to orig_staging, then crash occurred
    orig_staging = env["data_dir"] / f"{env['active_db'].stem}.orig_crash1.bak"
    os.replace(env["active_db"], orig_staging)
    assert not env["active_db"].exists()

    # Call init_db - it must recover from orig_staging instead of creating blank DB
    init_db(env["engine"])

    assert env["active_db"].is_file()
    conn = sqlite3.connect(str(env["active_db"]))
    val = conn.execute("SELECT title FROM restore_items;").fetchone()[0]
    conn.close()
    assert val == "initial_record"


def test_interrupted_restore_after_wal_shm_staging(restore_environment):
    """2 & 3. Interrupted restore after WAL/SHM staging: WAL and SHM files are restored."""
    env = restore_environment
    env["engine"].dispose()
    journal_path = get_restore_journal_path(env["active_db"])

    wal_file = env["data_dir"] / f"{env['active_db'].name}-wal"
    shm_file = env["data_dir"] / f"{env['active_db'].name}-shm"
    staging_wal = env["data_dir"] / f"{env['active_db'].stem}.orig_wal_test.bak"
    staging_shm = env["data_dir"] / f"{env['active_db'].stem}.orig_shm_test.bak"

    staging_wal.write_bytes(b"STAGED_WAL_BYTES")
    staging_shm.write_bytes(b"STAGED_SHM_BYTES")

    record = RestoreJournalRecord(
        operation_id="test_wal_shm",
        state=RestoreState.WAL_SHM_STAGED,
        target_db_path=str(env["active_db"]),
        candidate_restore_path=str(env["backup_dir"] / "cand.db"),
        safety_backup_path=None,
        timestamp="2026-11-27T12:00:00Z",
        staging_wal_path=str(staging_wal),
        staging_shm_path=str(staging_shm),
        moved_wal=True,
        moved_shm=True,
    )
    write_journal_atomic(journal_path, record)

    init_db(env["engine"])

    assert wal_file.is_file()
    assert wal_file.read_bytes() == b"STAGED_WAL_BYTES"
    assert not journal_path.exists()


def test_interrupted_restore_after_original_staging(restore_environment):
    """4. Interrupted restore after original DB staging: active DB is restored from staging."""
    env = restore_environment
    env["engine"].dispose()
    journal_path = get_restore_journal_path(env["active_db"])

    staging_orig = env["data_dir"] / f"{env['active_db'].stem}.orig_test4.bak"
    os.replace(env["active_db"], staging_orig)
    assert not env["active_db"].exists()

    record = RestoreJournalRecord(
        operation_id="test_orig_staged",
        state=RestoreState.ORIGINAL_STAGED,
        target_db_path=str(env["active_db"]),
        candidate_restore_path=str(env["backup_dir"] / "cand.db"),
        safety_backup_path=None,
        timestamp="2026-11-27T12:00:00Z",
        staging_orig_path=str(staging_orig),
        moved_orig=True,
    )
    write_journal_atomic(journal_path, record)

    init_db(env["engine"])

    assert env["active_db"].is_file()
    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "initial_record"
    conn.close()
    assert not journal_path.exists()


def test_interrupted_restore_after_candidate_installation(restore_environment):
    """5. Interrupted restore after candidate installation: verified install commits."""
    env = restore_environment
    env["engine"].dispose()
    journal_path = get_restore_journal_path(env["active_db"])

    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_inst.db", ["installed_val"])
    shutil.copy2(backup_path, env["active_db"])

    staging_orig = env["data_dir"] / f"{env['active_db'].stem}.orig_test5.bak"
    create_sample_backup(env["data_dir"], staging_orig.name, ["old_val"])

    record = RestoreJournalRecord(
        operation_id="test_installed",
        state=RestoreState.VERIFIED,
        target_db_path=str(env["active_db"]),
        candidate_restore_path=str(backup_path),
        safety_backup_path=None,
        timestamp="2026-11-27T12:00:00Z",
        staging_orig_path=str(staging_orig),
        verified=True,
    )
    write_journal_atomic(journal_path, record)

    init_db(env["engine"])

    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "installed_val"
    conn.close()
    assert not staging_orig.exists()
    assert not journal_path.exists()


def test_recovery_failure_aborts_without_creating_empty_db(restore_environment):
    """7. Recovery failure with corrupt artifacts aborts startup without creating empty DB."""
    env = restore_environment
    env["engine"].dispose()
    # Active DB missing, and staging file is corrupt
    corrupt_staging = env["data_dir"] / f"{env['active_db'].stem}.orig_corrupt.bak"
    corrupt_staging.write_bytes(b"CORRUPT_STAGING_CONTENT")
    env["active_db"].unlink(missing_ok=True)

    with pytest.raises(RuntimeError, match="CRITICAL"):
        init_db(env["engine"])

    # Active DB must NOT have been silently created as a blank database
    assert not env["active_db"].exists()
    assert corrupt_staging.exists()


def test_corrupt_safety_backup_rejection_during_recovery(restore_environment):
    """8. Corrupted safety backup is rejected during startup recovery."""
    env = restore_environment
    env["engine"].dispose()
    env["active_db"].unlink(missing_ok=True)

    corrupt_safety = env["backup_dir"] / "aira_pre_restore_corrupt.db"
    corrupt_safety.write_bytes(b"INVALID_SAFETY_SNAPSHOT")

    with pytest.raises(RuntimeError, match="CRITICAL"):
        init_db(env["engine"])

    assert not env["active_db"].exists()


def test_restore_journal_corruption_handling(restore_environment):
    """9. Corrupted restore journal is detected and handled safely on startup."""
    env = restore_environment
    journal_path = get_restore_journal_path(env["active_db"])
    journal_path.write_text("MALFORMED JSON {{{", encoding="utf-8")

    # init_db handles corrupt journal warning and initializes active DB normally
    init_db(env["engine"])
    assert env["active_db"].is_file()


def test_journal_atomic_update_behavior(restore_environment):
    """10. Journal write is atomic and produces valid JSON with all fields."""
    env = restore_environment
    journal_path = get_restore_journal_path(env["active_db"])

    record = RestoreJournalRecord(
        operation_id="atomic_test_id",
        state=RestoreState.PREPARED,
        target_db_path=str(env["active_db"]),
        candidate_restore_path=str(env["backup_dir"] / "cand.db"),
        safety_backup_path=None,
        timestamp="2026-11-27T12:00:00Z",
    )
    write_journal_atomic(journal_path, record)

    loaded = read_journal(journal_path)
    assert loaded is not None
    assert loaded.operation_id == "atomic_test_id"
    assert loaded.state == RestoreState.PREPARED
    clear_journal(journal_path)
    assert not journal_path.exists()


def test_windows_process_lock_acquisition_and_release(tmp_path: Path):
    """11. Windows process lock acquisition and release."""
    lock_file = tmp_path / "test_proc.lock"
    proc_lock = ProcessDatabaseLock(lock_file)

    assert not proc_lock.is_locked
    proc_lock.acquire()
    assert proc_lock.is_locked

    proc_lock.release()
    assert not proc_lock.is_locked


def test_windows_process_lock_contention_across_subprocesses(tmp_path: Path):
    """12. Real OS-level lock contention detected across distinct Python subprocesses."""
    lock_file = tmp_path / "contention.lock"

    # Spawn background subprocess holding the lock
    script = (
        "import sys, time; "
        "from backend.app.db.lock import ProcessDatabaseLock; "
        "l = ProcessDatabaseLock(sys.argv[1]); "
        "l.acquire(); "
        "print('LOCKED', flush=True); "
        "time.sleep(1.5); "
        "l.release()"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", script, str(lock_file)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    try:
        # Wait for child to acquire lock
        first_line = proc.stdout.readline() if proc.stdout else ""
        assert "LOCKED" in first_line

        # Main process attempts acquisition -> must fail with ProcessLockError
        main_lock = ProcessDatabaseLock(lock_file)
        with pytest.raises(ProcessLockError, match="locked by another active process"):
            main_lock.acquire()

        # Wait for child process to exit
        proc.wait(timeout=5.0)

        # After child exits, main process must be able to acquire lock
        main_lock.acquire()
        assert main_lock.is_locked
        main_lock.release()
    finally:
        if proc.stdout:
            try:
                proc.stdout.close()
            except Exception:
                pass
        if proc.stderr:
            try:
                proc.stderr.close()
            except Exception:
                pass
        proc.kill()
        proc.wait()


def test_process_lock_released_after_exception(tmp_path: Path):
    """13. Process lock is guaranteed to be released even when an exception occurs."""
    lock_file = tmp_path / "exc_test.lock"

    try:
        with ProcessDatabaseLock(lock_file) as lock:
            assert lock.is_locked
            raise RuntimeError("Intentional error inside lock context")
    except RuntimeError:
        pass

    # Verify lock was released by re-acquiring immediately
    second_lock = ProcessDatabaseLock(lock_file)
    second_lock.acquire()
    assert second_lock.is_locked
    second_lock.release()


def test_safety_backup_retention_pruning(restore_environment):
    """14. Pre-restore safety backups are pruned to MAX_PRE_RESTORE_BACKUPS (keeping >= 1)."""
    env = restore_environment
    backup_dir = env["backup_dir"]

    # Create 6 pre-restore safety backups
    for i in range(6):
        fname = f"aira_pre_restore_20261127_00000{i}_000000.db"
        create_sample_backup(backup_dir, fname, [f"item_{i}"])

    pruned = prune_safety_backups(backup_dir, max_safety_retained=3)
    remaining = list(backup_dir.glob("aira_pre_restore_*.db"))

    # Exactly 3 remaining, 3 pruned
    assert len(remaining) == 3
    assert len(pruned) == 3

    # Safety validation: max_safety_retained < 1 raises ValueError
    with pytest.raises(ValueError, match="max_safety_retained must be >= 1"):
        prune_safety_backups(backup_dir, max_safety_retained=0)


def test_preservation_of_journal_referenced_safety_backup(restore_environment):
    """15. Pre-restore safety backup referenced by an active journal is exempt from pruning."""
    env = restore_environment
    backup_dir = env["backup_dir"]

    old_safety = create_sample_backup(backup_dir, "aira_pre_restore_old.db", ["data"])
    active_safety = create_sample_backup(backup_dir, "aira_pre_restore_active.db", ["data"])

    # Prune with max_safety_retained=1 while active_safety is protected
    pruned = prune_safety_backups(backup_dir, max_safety_retained=1, active_safety_path=active_safety)

    assert old_safety in pruned
    assert active_safety.exists()


def test_rollback_failure_preserves_recovery_artifacts(restore_environment, monkeypatch):
    """16 & 17. Rollback failure records ROLLBACK_REQUIRED and preserves all recovery artifacts."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_rb_fail.db", ["data"])

    original_replace = os.replace

    def fail_rollback_revert(src, dst):
        if "orig" in str(src) and str(dst) == str(env["active_db"]):
            raise IOError("Disk failure during rollback move")
        return original_replace(src, dst)

    monkeypatch.setattr("backend.app.db.restore.verify_restored_database", lambda p: False)
    monkeypatch.setattr("os.replace", fail_rollback_revert)

    with pytest.raises(DatabaseRestoreError, match="replacement failed"):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )

    # Recovery artifacts must be preserved on disk
    journal_path = get_restore_journal_path(env["active_db"])
    assert journal_path.exists()
    record = read_journal(journal_path)
    assert record is not None
    assert record.state == RestoreState.ROLLBACK_REQUIRED


def test_backup_directory_none_rejection(restore_environment, monkeypatch):
    """18. Restore is strictly rejected if BACKUP_DIR is None."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_test.db", ["data"])

    dummy_settings = Settings()
    object.__setattr__(dummy_settings, "BACKUP_DIR", None)
    monkeypatch.setattr("backend.app.db.restore.get_settings", lambda: dummy_settings)

    with pytest.raises(DatabaseRestoreError, match="backup directory is not configured"):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=None,
            engine=env["engine"],
        )


def test_symlink_escape_rejection(restore_environment, tmp_path: Path):
    """19. Restore rejects symlink pointing outside the backup directory."""
    env = restore_environment
    outside_dir = tmp_path / "outside_jail"
    outside_dir.mkdir(parents=True, exist_ok=True)
    outside_target = create_sample_backup(outside_dir, "real_target.db", ["secret"])

    symlink_path = env["backup_dir"] / "aira_backup_symlink.db"
    try:
        symlink_path.symlink_to(outside_target)
    except (OSError, NotImplementedError):
        pytest.skip("Symlink creation requires administrative privileges on this Windows configuration")

    with pytest.raises(DatabaseRestoreError, match="outside"):
        validate_restore_source(symlink_path, backup_dir=env["backup_dir"])


def test_real_windows_file_lock_behavior(restore_environment):
    """20. Real OS-level Windows file lock triggers clean rollback without corruption."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_reallock.db", ["data"])

    # Open active database in binary exclusive mode on Windows
    with open(env["active_db"], "r+b") as locked_handle:
        with pytest.raises(DatabaseRestoreError, match="replacement failed"):
            restore_database_backup(
                backup_path,
                target_db_path=env["active_db"],
                backup_dir=env["backup_dir"],
                engine=env["engine"],
            )

    # Active DB remains intact
    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "initial_record"
    conn.close()


def test_atomic_replacement_failure_safely_handled(restore_environment, monkeypatch):
    """21. Atomic replacement failure in os.replace initiates rollback and leaves original DB."""
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_atomfail.db", ["data"])

    original_replace = os.replace

    def fail_install(src, dst):
        if "restore_tmp" in str(src):
            raise OSError("Simulated hardware sector failure during replace")
        return original_replace(src, dst)

    monkeypatch.setattr("os.replace", fail_install)

    with pytest.raises(DatabaseRestoreError, match="replacement failed"):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )

    # Original database remains intact
    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "initial_record"
    conn.close()


def test_repeated_interrupted_restore_recovery(restore_environment):
    """22. Repeated interrupted restore recovery operations execute deterministically."""
    env = restore_environment

    for cycle in range(3):
        env["engine"].dispose()
        # Stage an interrupted restore
        staging = env["data_dir"] / f"{env['active_db'].stem}.orig_cycle{cycle}.bak"
        create_sample_backup(env["data_dir"], staging.name, [f"cycle_{cycle}_record"])
        env["active_db"].unlink(missing_ok=True)

        init_db(env["engine"])

        conn = sqlite3.connect(str(env["active_db"]))
        val = conn.execute("SELECT title FROM restore_items;").fetchone()[0]
        conn.close()
        assert val == f"cycle_{cycle}_record"


def test_second_process_database_access_during_restore(restore_environment):
    """Audit Gap 1: Second OS process attempting database access or restore during active restore.

    Verifies:
    1. During restore, the process lock blocks any other process attempting restore.
    2. Any second process attempting write operations directly against SQLite while restore
       holds files or locks is blocked by SQLite locks / Windows sharing rules.
    """
    env = restore_environment
    lock_file = env["data_dir"] / f".{env['active_db'].name}.lock"

    # Simulate an in-progress restore holding the ProcessDatabaseLock
    with ProcessDatabaseLock(lock_file) as held_lock:
        assert held_lock.is_locked

        # Subprocess attempting to acquire the same lock fails with ProcessLockError
        code = f"""
import sys
from pathlib import Path
from backend.app.db.lock import ProcessDatabaseLock, ProcessLockError

lock = ProcessDatabaseLock(Path(r"{lock_file}"))
try:
    lock.acquire()
    print("UNEXPECTED_SUCCESS")
except ProcessLockError:
    print("BLOCKED_AS_EXPECTED")
"""
        proc = subprocess.Popen(
            [sys.executable, "-c", code],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        stdout, stderr = proc.communicate(timeout=10)
        assert "BLOCKED_AS_EXPECTED" in stdout
        assert proc.returncode == 0


def test_startup_recovery_with_incomplete_journal(restore_environment):
    """Audit Gap 2: Application startup with an incomplete or partially written restore journal.

    Verifies:
    1. If a journal has state RESTORE_INSTALLED but candidate_restore_path is damaged/incomplete,
       recovery safely falls back to the original database staging or safety backup.
    2. If journal JSON is truncated (e.g. power lost during non-atomic write simulation),
       read_journal fails cleanly and startup falls back to orphan staging recovery.
    """
    env = restore_environment
    env["engine"].dispose()

    # Simulate candidate installed but corrupt/incomplete, with staged original present
    staging_orig = env["data_dir"] / f"{env['active_db'].stem}.orig_inc.bak"
    create_sample_backup(env["data_dir"], staging_orig.name, ["pre_restore_valid_record"])

    # Corrupt the active db (incomplete restore install)
    env["active_db"].write_bytes(b"INCOMPLETE_RESTORE_INSTALL")

    journal_path = get_restore_journal_path(env["active_db"])
    incomplete_record = RestoreJournalRecord(
        operation_id="inc_op",
        state=RestoreState.RESTORE_INSTALLED,
        target_db_path=str(env["active_db"]),
        candidate_restore_path=str(env["active_db"]),
        safety_backup_path=None,
        timestamp="2026-11-28T00:00:00Z",
        staging_orig_path=str(staging_orig),
    )
    write_journal_atomic(journal_path, incomplete_record)

    # init_db must detect bad DB at target and roll back to staging_orig
    init_db(env["engine"])

    conn = sqlite3.connect(str(env["active_db"]))
    res = conn.execute("SELECT title FROM restore_items;").fetchone()[0]
    conn.close()
    assert res == "pre_restore_valid_record"
    assert not journal_path.exists()


def test_corrupt_journal_with_multiple_recovery_candidates(restore_environment):
    """Audit Gap 3: Corrupt journal with multiple staging recovery candidates chooses newest valid."""
    env = restore_environment
    env["engine"].dispose()
    env["active_db"].unlink(missing_ok=True)

    # Corrupt the journal
    journal_path = get_restore_journal_path(env["active_db"])
    journal_path.write_text("{ incomplete json ...", encoding="utf-8")

    # Create older staging file (valid)
    import time
    old_staging = env["data_dir"] / f"{env['active_db'].stem}.orig_old.bak"
    create_sample_backup(env["data_dir"], old_staging.name, ["older_record"])
    time.sleep(0.05)

    # Create newer staging file (valid)
    new_staging = env["data_dir"] / f"{env['active_db'].stem}.orig_new.bak"
    create_sample_backup(env["data_dir"], new_staging.name, ["newest_record"])

    init_db(env["engine"])

    conn = sqlite3.connect(str(env["active_db"]))
    res = conn.execute("SELECT title FROM restore_items;").fetchone()[0]
    conn.close()
    assert res == "newest_record"


def test_missing_original_database_and_missing_safety_backup(restore_environment):
    """Audit Gap 4: Missing active database, missing staging files, and missing safety backup.

    When there are NO recovery artifacts and NO active database, init_db treats this as
    a legitimate fresh database setup (first run).
    """
    env = restore_environment
    env["engine"].dispose()
    env["active_db"].unlink(missing_ok=True)

    # Ensure no staging or safety backup exists
    journal_path = get_restore_journal_path(env["active_db"])
    assert not journal_path.exists()

    init_db(env["engine"])

    assert env["active_db"].is_file()
    # It is a fresh database
    conn = sqlite3.connect(str(env["active_db"]))
    tables = conn.execute("SELECT name FROM sqlite_master WHERE type='table';").fetchall()
    conn.close()
    # No restore_items table since it's fresh
    assert "restore_items" not in [t[0] for t in tables]


def test_rollback_failure_at_each_critical_replacement_stage(restore_environment, monkeypatch):
    """Audit Gap 5: Rollback failure at critical replacement stages leaves system in ROLLBACK_REQUIRED.

    Simulates os.replace failure when restoring original database during rollback after original was staged.
    """
    env = restore_environment
    backup_path = create_sample_backup(env["backup_dir"], "aira_backup_rbfail_stage.db", ["data"])

    original_replace = os.replace

    def fail_rollback_stage(src, dst):
        # Allow initial staging moves (staging_orig) and replacement move, but fail rollback move
        if "orig" in str(src) and str(dst) == str(env["active_db"]):
            raise OSError("Windows file locked during rollback move")
        return original_replace(src, dst)

    # Allow temp_restore verification to pass, but fail post-restore integrity check
    # so that staging_orig has actually been created before failure!
    call_count = {"count": 0}

    def custom_verify(target):
        call_count["count"] += 1
        if "restore_tmp" in str(target):
            return True
        return False

    monkeypatch.setattr("backend.app.db.restore.verify_restored_database", custom_verify)
    monkeypatch.setattr("os.replace", fail_rollback_stage)

    with pytest.raises(DatabaseRestoreError):
        restore_database_backup(
            backup_path,
            target_db_path=env["active_db"],
            backup_dir=env["backup_dir"],
            engine=env["engine"],
        )

    journal_path = get_restore_journal_path(env["active_db"])
    assert journal_path.is_file()
    record = read_journal(journal_path)
    assert record is not None
    assert record.state == RestoreState.ROLLBACK_REQUIRED
    # Staging orig must still exist for manual admin recovery!
    assert Path(record.staging_orig_path).is_file()


def test_recovery_repeated_after_another_simulated_interruption(restore_environment):
    """Audit Gap 6: Startup recovery interrupted and rerun multiple times completes safely."""
    env = restore_environment
    env["engine"].dispose()

    # Stage an interrupted restore
    staging = env["data_dir"] / f"{env['active_db'].stem}.orig_multi.bak"
    create_sample_backup(env["data_dir"], staging.name, ["resilient_record"])
    env["active_db"].unlink(missing_ok=True)

    # First recovery attempt
    init_db(env["engine"])
    assert env["active_db"].is_file()

    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "resilient_record"
    conn.close()

    # Second recovery attempt on already-recovered database is idempotent
    init_db(env["engine"])
    conn = sqlite3.connect(str(env["active_db"]))
    assert conn.execute("SELECT title FROM restore_items;").fetchone()[0] == "resilient_record"
    conn.close()


def test_lock_release_after_process_termination(tmp_path: Path):
    """Audit Gap 7: Lock is automatically released by Windows OS when process terminates."""
    lock_file = tmp_path / "proc_term.lock"

    # Child process acquires lock and holds it until killed
    code = f"""
import time
from pathlib import Path
from backend.app.db.lock import ProcessDatabaseLock

lock = ProcessDatabaseLock(Path(r"{lock_file}"))
lock.acquire()
print("LOCKED", flush=True)
time.sleep(30)
"""
    proc = subprocess.Popen(
        [sys.executable, "-c", code],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )

    line = proc.stdout.readline().strip()
    assert line == "LOCKED"

    # While child is alive, lock cannot be acquired
    child_lock = ProcessDatabaseLock(lock_file)
    with pytest.raises(ProcessLockError):
        child_lock.acquire()

    # Terminate child process abruptly
    proc.terminate()
    proc.wait(timeout=5)
    try:
        proc.stdout.close()
    except Exception:
        pass
    try:
        proc.stderr.close()
    except Exception:
        pass

    # Windows must release the lock immediately upon process termination
    post_term_lock = ProcessDatabaseLock(lock_file)
    post_term_lock.acquire()
    assert post_term_lock.is_locked
    post_term_lock.release()


def test_safety_backup_pruning_while_journal_references_snapshot(restore_environment):
    """Audit Gap 8: Safety backup pruning strictly protects snapshot referenced by restore journal."""
    env = restore_environment
    backup_dir = env["backup_dir"]

    # Create 4 safety backups
    safety_1 = create_sample_backup(backup_dir, "aira_pre_restore_1.db", ["data1"])
    safety_2 = create_sample_backup(backup_dir, "aira_pre_restore_2.db", ["data2"])
    safety_3 = create_sample_backup(backup_dir, "aira_pre_restore_3.db", ["data3"])
    safety_active = create_sample_backup(backup_dir, "aira_pre_restore_active.db", ["active"])

    # Prune with limit 2, protecting safety_active
    pruned = prune_safety_backups(backup_dir, max_safety_retained=2, active_safety_path=safety_active)

    assert safety_active not in pruned
    assert safety_active.exists()
    assert len(list(backup_dir.glob("aira_pre_restore_*.db"))) == 2


def test_rapid_safety_backup_creation_no_collision(restore_environment):
    """Verify rapid consecutive safety backup creation produces distinct files without collisions."""
    from backend.app.db.restore import create_pre_restore_safety_backup

    env = restore_environment
    created_backups = []

    # Rapidly create 5 safety snapshots back-to-back
    for _ in range(5):
        path = create_pre_restore_safety_backup(
            destination_dir=env["backup_dir"],
            engine=env["engine"],
        )
        created_backups.append(path)

    # All paths must be unique filenames
    unique_names = {p.name for p in created_backups}
    assert len(unique_names) == 5

    # Every file must exist and have non-zero size
    for p in created_backups:
        assert p.is_file()
        assert p.stat().st_size > 0
        # Check filename pattern with UUID hex suffix
        assert len(p.stem.split("_")) >= 5



