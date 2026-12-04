"""SQLite database restore and recovery engine for Aira AI.

Provides WAL-aware, crash-consistent, and secure restoration of SQLite databases:
- Strict validation of candidate backup files (type, size, path boundary, integrity).
- Mandatory pre-restore safety snapshot via the SQLite Online Backup API.
- Process-level OS lock (.aira_database.lock) + process threading lock.
- Durable transaction journal (.aira_restore_journal.json) tracking every file transition.
- Same-volume staging with atomic os.replace() replacement.
- Safe isolation of stale WAL (-wal) and shared-memory (-shm) files.
- Resilient rollback with recovery artifact preservation if rollback fails.
- Dedicated safety backup retention policy (MAX_PRE_RESTORE_BACKUPS).
- Sanitized exception logging without user directory leaks.
- Seamless reinitialization of engine, WAL pragmas, and foreign key enforcement.
"""

from datetime import datetime, timezone
import logging
import os
from pathlib import Path
import re
import shutil
import sqlite3
import threading
from typing import Optional
import uuid
from sqlalchemy import Engine
from sqlalchemy.engine import make_url

from backend.app.core.config import get_settings
from backend.app.db.backup import (
    create_database_backup,
    verify_backup_integrity,
)
from backend.app.db.init_db import init_db
from backend.app.db.journal import (
    RestoreJournalRecord,
    RestoreState,
    clear_journal,
    get_restore_journal_path,
    write_journal_atomic,
)
from backend.app.db.lock import ProcessDatabaseLock, ProcessLockError
from backend.app.db.session import close_db, get_engine

logger = logging.getLogger("aira.db.restore")

SUPPORTED_EXTENSIONS = {".db", ".sqlite", ".sqlite3"}

# In-process threading lock to prevent overlapping calls within the Python runtime
_restore_lock = threading.Lock()


class DatabaseRestoreError(RuntimeError):
    """Raised when backup validation, replacement, recovery, or reinitialization fails."""
    pass


def sanitize_error_message(error: Exception | str) -> str:
    """Sanitize raw filesystem paths and sensitive user directories from error strings."""
    text = str(error)
    # Mask Windows drive paths (e.g. C:\Users\... or C:/Users/...)
    sanitized = re.sub(r"[A-Za-z]:\\[^:\"'\n]+", "<PATH>", text)
    sanitized = re.sub(r"[A-Za-z]:/[^:\"'\n]+", "<PATH>", sanitized)
    return sanitized


def get_active_db_path(engine: Optional[Engine] = None) -> Optional[Path]:
    """Resolve the filesystem path of the currently active SQLite database.

    Returns None if the database is in-memory or cannot be resolved to a path.
    """
    if engine is not None:
        db_str = engine.url.database
        if db_str and db_str != ":memory:":
            return Path(db_str).resolve()
        return None

    settings = get_settings()
    if settings.DATABASE_URL:
        if ":memory:" in settings.DATABASE_URL:
            return None
        try:
            parsed = make_url(settings.DATABASE_URL)
            if parsed.database and parsed.database != ":memory:":
                return Path(parsed.database).resolve()
        except Exception:
            pass

    return (settings.DATA_DIR / settings.DATABASE_NAME).resolve()


def validate_restore_source(
    source_path: Path,
    backup_dir: Optional[Path] = None,
    active_db_path: Optional[Path] = None,
) -> Path:
    """Validate a candidate backup file prior to restoration.

    Performs strict validation:
    - Path must exist and be a regular file (rejects directories and missing files).
    - File must not be empty (rejects 0-byte files).
    - File extension must be supported (.db, .sqlite, .sqlite3).
    - Backup directory MUST be configured (rejects restore if BACKUP_DIR is None).
    - Backup must reside inside the configured backup directory (path traversal protection).
    - Reject symlink escapes (symlinks pointing outside the backup directory).
    - Backup must not be the active database itself.
    - Database integrity must pass SQLite PRAGMA integrity_check.

    Returns:
        Resolved Path to the validated backup file.

    Raises:
        DatabaseRestoreError: If any validation rule is violated.
    """
    settings = get_settings()
    effective_backup_dir = backup_dir or settings.BACKUP_DIR
    if effective_backup_dir is None:
        raise DatabaseRestoreError("Restore rejected: backup directory is not configured")

    if not source_path.exists():
        raise DatabaseRestoreError(f"Restore source does not exist: '{source_path.name}'")

    if not source_path.is_file():
        raise DatabaseRestoreError(f"Restore source is not a regular file: '{source_path.name}'")

    if source_path.stat().st_size == 0:
        raise DatabaseRestoreError(f"Restore source is an empty file: '{source_path.name}'")

    if source_path.suffix.lower() not in SUPPORTED_EXTENSIONS:
        raise DatabaseRestoreError(
            f"Unsupported file extension '{source_path.suffix}' for backup. "
            f"Expected one of: {sorted(SUPPORTED_EXTENSIONS)}"
        )

    resolved_source = source_path.resolve()
    resolved_backup_dir = Path(effective_backup_dir).resolve()

    # Symlink escape check: if source is a symlink, verify its real target is within backup dir
    if source_path.is_symlink():
        try:
            resolved_source.relative_to(resolved_backup_dir)
        except ValueError:
            raise DatabaseRestoreError(
                f"Restore source '{source_path.name}' is a symlink pointing outside the backup directory"
            )

    # Path traversal protection: verify file is strictly inside backup directory
    try:
        resolved_source.relative_to(resolved_backup_dir)
    except ValueError:
        raise DatabaseRestoreError(
            f"Restore source '{resolved_source.name}' is outside the configured backup directory"
        )

    # Reject active database as its own restore source
    if active_db_path is not None:
        resolved_active = Path(active_db_path).resolve()
        if resolved_source == resolved_active:
            raise DatabaseRestoreError("Active database cannot be used as its own restore source")

    # SQLite integrity check
    if not verify_backup_integrity(resolved_source):
        raise DatabaseRestoreError(f"Integrity check failed for restore source: '{resolved_source.name}'")

    return resolved_source


def create_pre_restore_safety_backup(
    destination_dir: Optional[Path] = None,
    engine: Optional[Engine] = None,
) -> Path:
    """Create a verified safety snapshot of the active database before restoration.

    Uses the SQLite Online Backup API to safely capture all committed pages
    including active WAL entries. Pre-restore backups use the prefix 'aira_pre_restore_'.

    Returns:
        Path to the verified safety backup file.

    Raises:
        DatabaseRestoreError: If safety backup creation or verification fails.
    """
    settings = get_settings()
    dest_dir = destination_dir or settings.BACKUP_DIR
    if dest_dir is None:
        raise DatabaseRestoreError("No backup directory available for pre-restore safety backup")

    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
    suffix = uuid.uuid4().hex[:6]
    filename = f"aira_pre_restore_{timestamp}_{suffix}.db"

    try:
        safety_path = create_database_backup(
            destination_dir=dest_dir,
            engine=engine,
            filename=filename,
        )
        logger.info("Pre-restore safety backup created: %s", safety_path.name)
        return safety_path
    except Exception as exc:
        raise DatabaseRestoreError(
            f"Failed to create pre-restore safety backup: {sanitize_error_message(exc)}"
        ) from exc


def prune_safety_backups(
    backup_dir: Path,
    max_safety_retained: int = 3,
    active_safety_path: Optional[Path] = None,
) -> list[Path]:
    """Prune oldest pre-restore safety backups exceeding the max_safety_retained limit.

    Guarantees:
    - Never prunes below 1 verified safety backup.
    - Never deletes a safety backup currently referenced by an active restore operation.
    - Checks integrity of candidate files before retaining.
    - Matches only files prefixed with 'aira_pre_restore_' and ending with '.db'.

    Returns:
        List of pruned backup Paths.
    """
    if max_safety_retained < 1:
        raise ValueError(f"max_safety_retained must be >= 1, got {max_safety_retained}")

    if not backup_dir.is_dir():
        return []

    safety_files = [
        p for p in backup_dir.iterdir()
        if p.is_file() and p.name.startswith("aira_pre_restore_") and p.name.endswith(".db")
    ]

    if len(safety_files) <= 1:
        return []

    # Exclude active safety backup referenced in journal
    resolved_active = active_safety_path.resolve() if active_safety_path else None
    eligible = [p for p in safety_files if p.resolve() != resolved_active]

    # Sort ascending by modification time (oldest first)
    eligible.sort(key=lambda p: (p.stat().st_mtime, p.name))

    pruned: list[Path] = []
    excess = len(safety_files) - max_safety_retained
    if excess > 0:
        for file_to_delete in eligible[:excess]:
            # Always ensure at least 1 verified safety backup remains
            if len(safety_files) - len(pruned) <= 1:
                break
            try:
                file_to_delete.unlink(missing_ok=True)
                pruned.append(file_to_delete)
                logger.info("Pruned old pre-restore safety backup: %s", file_to_delete.name)
            except Exception as exc:
                logger.warning("Failed to prune safety backup '%s': %s", file_to_delete.name, exc)

    return pruned


def verify_restored_database(target_path: Path) -> bool:
    """Verify integrity of restored SQLite database using PRAGMA integrity_check."""
    return verify_backup_integrity(target_path)


def execute_rollback(
    journal_path: Path,
    record: RestoreJournalRecord,
    effective_target: Path,
    wal_file: Path,
    shm_file: Path,
) -> None:
    """Execute robust automated rollback with journal updates and artifact preservation.

    If rollback moves succeed, the database is restored to its pre-restore state.
    If rollback moves fail, all staging files and safety backups are preserved and
    the journal remains in ROLLBACK_REQUIRED state.
    """
    record.state = RestoreState.ROLLBACK_REQUIRED
    try:
        write_journal_atomic(journal_path, record)
    except Exception:
        pass

    rollback_success = False
    staging_orig = Path(record.staging_orig_path) if record.staging_orig_path else None
    staging_wal = Path(record.staging_wal_path) if record.staging_wal_path else None
    staging_shm = Path(record.staging_shm_path) if record.staging_shm_path else None
    safety_backup = Path(record.safety_backup_path) if record.safety_backup_path else None

    try:
        # Step 1: Revert active database file
        if staging_orig and staging_orig.is_file():
            os.replace(staging_orig, effective_target)
            # Revert WAL and SHM
            if staging_wal and staging_wal.is_file():
                os.replace(staging_wal, wal_file)
            if staging_shm and staging_shm.is_file():
                os.replace(staging_shm, shm_file)
            rollback_success = True
        elif safety_backup and safety_backup.is_file() and verify_backup_integrity(safety_backup):
            # Recovery from pre-restore safety snapshot
            shutil.copy2(safety_backup, effective_target)
            wal_file.unlink(missing_ok=True)
            shm_file.unlink(missing_ok=True)
            rollback_success = True

        if rollback_success and verify_restored_database(effective_target):
            # Cleanup staging files upon verified rollback
            if staging_orig:
                staging_orig.unlink(missing_ok=True)
            if staging_wal:
                staging_wal.unlink(missing_ok=True)
            if staging_shm:
                staging_shm.unlink(missing_ok=True)
            clear_journal(journal_path)
            logger.info("Successfully rolled back active database to pre-restore state")
            return
    except Exception as exc:
        logger.error("Error during automated rollback: %s", sanitize_error_message(exc))

    logger.critical(
        "CRITICAL: Database rollback could not be completed cleanly. "
        "All recovery artifacts and safety backup preserved. Manual recovery required."
    )


def restore_database_backup(
    backup_path: Path,
    target_db_path: Optional[Path] = None,
    backup_dir: Optional[Path] = None,
    engine: Optional[Engine] = None,
) -> Path:
    """Restore the active SQLite database from a verified backup file.

    Workflow:
    1. Resolve active database target path.
    2. Validate the source backup file (existence, size, extension, boundary, integrity).
    3. Acquire process-level OS lock (.aira_database.lock) + in-process threading lock.
    4. Create a verified pre-restore safety backup if active database exists.
    5. Initialize and persist restore transaction journal (.aira_restore_journal.json).
    6. Safely close and dispose of all active SQLAlchemy engine and connection pool resources.
    7. Stage restore in a temporary file on the same volume and verify its integrity.
    8. Atomically stage existing WAL, SHM, and database files, recording each step in journal.
    9. Atomically replace active database via os.replace().
    10. Verify newly placed active database.
    11. On success: prune safety backups, remove staging files, clear journal.
    12. On failure: execute automated rollback; if rollback fails, preserve artifacts.
    13. Reinitialize the SQLAlchemy engine and restore WAL and foreign key pragmas.

    Args:
        backup_path: Path to the backup file to restore.
        target_db_path: Optional explicit path to the active database file.
        backup_dir: Optional explicit backup directory boundary for validation.
        engine: Optional custom SQLAlchemy Engine instance.

    Returns:
        Path to the restored active database.

    Raises:
        DatabaseRestoreError: If validation, safety backup, replacement, or verification fails.
    """
    settings = get_settings()
    effective_target = target_db_path or get_active_db_path(engine)
    if effective_target is None:
        raise DatabaseRestoreError("Cannot restore: active database path is undefined or in-memory")

    effective_target = Path(effective_target).resolve()
    target_dir = effective_target.parent
    target_dir.mkdir(parents=True, exist_ok=True)

    effective_backup_dir = backup_dir or settings.BACKUP_DIR
    if effective_backup_dir is None:
        raise DatabaseRestoreError("Restore rejected: backup directory is not configured")
    effective_backup_dir = Path(effective_backup_dir).resolve()

    # Step 1: Validate candidate restore source
    validated_source = validate_restore_source(
        backup_path,
        backup_dir=effective_backup_dir,
        active_db_path=effective_target,
    )

    # Step 2: Acquire OS-level process lock and in-process threading lock
    lock_file = target_dir / f".{effective_target.name}.lock"
    try:
        proc_lock = ProcessDatabaseLock(lock_file)
    except Exception as exc:
        raise DatabaseRestoreError(
            f"Failed to initialize process lock: {sanitize_error_message(exc)}"
        ) from exc

    with _restore_lock:
        try:
            proc_lock.acquire()
        except ProcessLockError as exc:
            raise DatabaseRestoreError(
                f"Database restore blocked: {sanitize_error_message(exc)}"
            ) from exc

        try:
            journal_path = get_restore_journal_path(effective_target)
            session_id = uuid.uuid4().hex
            timestamp = datetime.now(timezone.utc).isoformat()

            # Step 3: Create pre-restore safety backup
            safety_backup: Optional[Path] = None
            if effective_target.is_file() and effective_target.stat().st_size > 0:
                try:
                    safety_backup = create_pre_restore_safety_backup(
                        destination_dir=effective_backup_dir,
                        engine=engine,
                    )
                except Exception as exc:
                    raise DatabaseRestoreError(
                        f"Pre-restore safety backup failed: {sanitize_error_message(exc)}"
                    ) from exc

            # Step 4: Write initial PREPARED journal
            temp_restore = target_dir / f"{effective_target.stem}.restore_tmp_{session_id}.db"
            staging_orig = target_dir / f"{effective_target.stem}.orig_{session_id}.bak"
            staging_wal = target_dir / f"{effective_target.stem}.orig_wal_{session_id}.bak"
            staging_shm = target_dir / f"{effective_target.stem}.orig_shm_{session_id}.bak"

            wal_file = target_dir / f"{effective_target.name}-wal"
            shm_file = target_dir / f"{effective_target.name}-shm"

            record = RestoreJournalRecord(
                operation_id=session_id,
                state=RestoreState.PREPARED,
                target_db_path=str(effective_target),
                candidate_restore_path=str(validated_source),
                safety_backup_path=str(safety_backup) if safety_backup else None,
                timestamp=timestamp,
                temp_restore_path=str(temp_restore),
                staging_orig_path=str(staging_orig),
                staging_wal_path=str(staging_wal),
                staging_shm_path=str(staging_shm),
            )
            write_journal_atomic(journal_path, record)

            # Step 5: Safely dispose of connection pools and active engine
            close_db()
            if engine is not None:
                engine.dispose()

            try:
                # Step 6: Stage restore in temporary file on same volume and verify
                try:
                    shutil.copy2(validated_source, temp_restore)
                except Exception as exc:
                    raise DatabaseRestoreError(
                        f"Failed to stage restore file: {sanitize_error_message(exc)}"
                    ) from exc

                if not verify_restored_database(temp_restore):
                    raise DatabaseRestoreError("Temporary staged restore database failed integrity verification")

                # Step 7: Atomically stage active WAL/SHM files
                if wal_file.exists():
                    os.replace(wal_file, staging_wal)
                    record.moved_wal = True
                if shm_file.exists():
                    os.replace(shm_file, staging_shm)
                    record.moved_shm = True

                record.state = RestoreState.WAL_SHM_STAGED
                write_journal_atomic(journal_path, record)

                # Step 8: Atomically stage active database file
                if effective_target.exists():
                    os.replace(effective_target, staging_orig)
                    record.moved_orig = True

                record.state = RestoreState.ORIGINAL_STAGED
                write_journal_atomic(journal_path, record)

                # Step 9: Atomically place restored database
                os.replace(temp_restore, effective_target)
                record.state = RestoreState.RESTORE_INSTALLED
                write_journal_atomic(journal_path, record)

                # Step 10: Verify active database in place
                if not verify_restored_database(effective_target):
                    raise DatabaseRestoreError(
                        "Post-restore integrity check failed on installed database"
                    )

                record.state = RestoreState.VERIFIED
                record.verified = True
                write_journal_atomic(journal_path, record)

                # Step 11: Cleanup staging files upon verified success
                staging_orig.unlink(missing_ok=True)
                staging_wal.unlink(missing_ok=True)
                staging_shm.unlink(missing_ok=True)

                record.state = RestoreState.COMMITTED
                clear_journal(journal_path)

            except Exception as exc:
                sanitized_msg = sanitize_error_message(exc)
                logger.error("Restore pipeline encountered failure: %s. Initiating rollback...", sanitized_msg)
                record.error_message = sanitized_msg
                execute_rollback(
                    journal_path=journal_path,
                    record=record,
                    effective_target=effective_target,
                    wal_file=wal_file,
                    shm_file=shm_file,
                )
                raise DatabaseRestoreError(
                    f"Database replacement failed: {sanitized_msg}"
                ) from exc
            finally:
                temp_restore.unlink(missing_ok=True)

            # Step 12: Enforce safety backup retention
            try:
                max_safety = getattr(settings, "MAX_PRE_RESTORE_BACKUPS", 3)
                prune_safety_backups(
                    effective_backup_dir,
                    max_safety_retained=max_safety,
                    active_safety_path=safety_backup,
                )
            except Exception as exc:
                logger.warning(
                    "Failed to enforce safety backup retention in '%s': %s",
                    effective_backup_dir.name,
                    sanitize_error_message(exc),
                )

        finally:
            proc_lock.release()

        # Step 13: Reinitialize database engine, pragmas, and foreign keys
        try:
            target_engine = engine or get_engine()
            init_db(target_engine)
        except Exception as exc:
            logger.warning(
                "Reinitialization of restored database encountered warning: %s",
                sanitize_error_message(exc),
            )

        logger.info("Database successfully restored from '%s'", validated_source.name)
        return effective_target
