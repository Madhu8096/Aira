"""Database directory creation, PRAGMA configuration, and startup recovery verification."""

import logging
import os
from pathlib import Path
import shutil
from typing import Optional
from sqlalchemy import Engine, text

from backend.app.core.config import get_settings
from backend.app.core.logging import get_logger
from backend.app.db.backup import verify_backup_integrity
from backend.app.db.journal import (
    RestoreJournalRecord,
    RestoreState,
    clear_journal,
    get_restore_journal_path,
    read_journal,
)
from backend.app.db.session import get_engine

logger = get_logger(__name__)


def recover_interrupted_restore(db_path: Path) -> None:
    """Detect and recover from an interrupted database restore prior to connection.

    Prevents silent creation of blank databases if an OS crash or power failure
    occurred during a multi-file restore operation.
    """
    resolved_db = Path(db_path).resolve()
    target_dir = resolved_db.parent
    journal_path = get_restore_journal_path(resolved_db)

    wal_file = target_dir / f"{resolved_db.name}-wal"
    shm_file = target_dir / f"{resolved_db.name}-shm"

    # Branch 1: Durable restore journal exists
    if journal_path.is_file():
        logger.warning(
            "Found active restore transaction journal for '%s'. Inspecting state...",
            resolved_db.name,
        )
        record: Optional[RestoreJournalRecord] = None
        try:
            record = read_journal(journal_path)
        except Exception as exc:
            logger.error("Restore journal is corrupt or unreadable: %s", exc)

        if record is not None:
            _recover_from_journal_record(
                journal_path=journal_path,
                record=record,
                db_path=resolved_db,
                wal_file=wal_file,
                shm_file=shm_file,
            )
            return

    # Branch 2: Journal missing/corrupt, but active DB is missing and orphan staging files or safety backups exist
    if (not resolved_db.exists() or resolved_db.stat().st_size == 0):
        orphan_orig_files = sorted(
            target_dir.glob(f"{resolved_db.stem}.orig_*.bak"),
            key=lambda p: p.stat().st_mtime,
            reverse=True,
        )
        settings = get_settings()
        safety_files = []
        if settings.BACKUP_DIR and settings.BACKUP_DIR.is_dir():
            safety_files = sorted(
                settings.BACKUP_DIR.glob("aira_pre_restore_*.db"),
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )

        if orphan_orig_files or safety_files:
            logger.warning(
                "Active database '%s' is missing but found %d orphan pre-restore backup(s) and %d safety backup(s). "
                "Attempting automated startup recovery...",
                resolved_db.name,
                len(orphan_orig_files),
                len(safety_files),
            )
            for candidate in orphan_orig_files:
                if verify_backup_integrity(candidate):
                    os.replace(candidate, resolved_db)
                    # Check for corresponding wal staging file
                    wal_candidates = list(target_dir.glob(f"{resolved_db.stem}.orig_wal_*.bak"))
                    if wal_candidates:
                        os.replace(wal_candidates[0], wal_file)
                    shm_candidates = list(target_dir.glob(f"{resolved_db.stem}.orig_shm_*.bak"))
                    if shm_candidates:
                        os.replace(shm_candidates[0], shm_file)

                    logger.info("Successfully recovered active database from '%s'", candidate.name)
                    clear_journal(journal_path)
                    return

            # If orphan files could not be verified, check safety backups in BACKUP_DIR
            for s_bak in safety_files:
                if verify_backup_integrity(s_bak):
                    shutil.copy2(s_bak, resolved_db)
                    wal_file.unlink(missing_ok=True)
                    shm_file.unlink(missing_ok=True)
                    logger.info("Successfully recovered active database from safety backup '%s'", s_bak.name)
                    clear_journal(journal_path)
                    return

            # If recovery artifacts exist but none could be restored, do NOT silently create empty DB!
            raise RuntimeError(
                f"CRITICAL: Active database '{resolved_db.name}' is missing and all recovery artifacts "
                "failed integrity verification. Preserving artifacts. Manual recovery required."
            )


def _recover_from_journal_record(
    journal_path: Path,
    record: RestoreJournalRecord,
    db_path: Path,
    wal_file: Path,
    shm_file: Path,
) -> None:
    """Execute recovery transition based on the persisted journal state."""
    state = record.state
    staging_orig = Path(record.staging_orig_path) if record.staging_orig_path else None
    staging_wal = Path(record.staging_wal_path) if record.staging_wal_path else None
    staging_shm = Path(record.staging_shm_path) if record.staging_shm_path else None
    temp_restore = Path(record.temp_restore_path) if record.temp_restore_path else None
    safety_backup = Path(record.safety_backup_path) if record.safety_backup_path else None

    logger.info("Recovering interrupted restore in state '%s'", state)

    if state == RestoreState.COMMITTED:
        # Restore completed; clean up any remaining staging files
        if staging_orig:
            staging_orig.unlink(missing_ok=True)
        if staging_wal:
            staging_wal.unlink(missing_ok=True)
        if staging_shm:
            staging_shm.unlink(missing_ok=True)
        if temp_restore:
            temp_restore.unlink(missing_ok=True)
        clear_journal(journal_path)
        return

    if state == RestoreState.PREPARED:
        # Active database was never touched
        if temp_restore:
            temp_restore.unlink(missing_ok=True)
        clear_journal(journal_path)
        return

    if state == RestoreState.WAL_SHM_STAGED:
        # Active DB file was not moved, but WAL/SHM were staged
        if staging_wal and staging_wal.is_file():
            os.replace(staging_wal, wal_file)
        if staging_shm and staging_shm.is_file():
            os.replace(staging_shm, shm_file)
        if temp_restore:
            temp_restore.unlink(missing_ok=True)
        clear_journal(journal_path)
        return

    if state == RestoreState.ORIGINAL_STAGED:
        # Active DB was staged, candidate was not yet installed
        if staging_orig and staging_orig.is_file() and verify_backup_integrity(staging_orig):
            os.replace(staging_orig, db_path)
            if staging_wal and staging_wal.is_file():
                os.replace(staging_wal, wal_file)
            if staging_shm and staging_shm.is_file():
                os.replace(staging_shm, shm_file)
            if temp_restore:
                temp_restore.unlink(missing_ok=True)
            clear_journal(journal_path)
            logger.info("Recovered active database from staged original")
            return
        elif safety_backup and safety_backup.is_file() and verify_backup_integrity(safety_backup):
            shutil.copy2(safety_backup, db_path)
            wal_file.unlink(missing_ok=True)
            shm_file.unlink(missing_ok=True)
            if temp_restore:
                temp_restore.unlink(missing_ok=True)
            clear_journal(journal_path)
            logger.info("Recovered active database from pre-restore safety backup")
            return

        raise RuntimeError(
            "CRITICAL: Failed to recover active database from ORIGINAL_STAGED state. "
            "Preserving artifacts for manual intervention."
        )

    # States: RESTORE_INSTALLED, VERIFIED, ROLLBACK_REQUIRED
    # Candidate restore was placed at db_path
    if state == RestoreState.VERIFIED and db_path.is_file() and verify_backup_integrity(db_path):
        # Database in place is verified and intact
        if staging_orig:
            staging_orig.unlink(missing_ok=True)
        if staging_wal:
            staging_wal.unlink(missing_ok=True)
        if staging_shm:
            staging_shm.unlink(missing_ok=True)
        if temp_restore:
            temp_restore.unlink(missing_ok=True)
        clear_journal(journal_path)
        logger.info("Installed restore database verified and committed")
        return

    # Rollback to pre-restore state
    if staging_orig and staging_orig.is_file() and verify_backup_integrity(staging_orig):
        os.replace(staging_orig, db_path)
        if staging_wal and staging_wal.is_file():
            os.replace(staging_wal, wal_file)
        if staging_shm and staging_shm.is_file():
            os.replace(staging_shm, shm_file)
        if temp_restore:
            temp_restore.unlink(missing_ok=True)
        clear_journal(journal_path)
        logger.info("Rolled back active database to pre-restore staged original")
        return

    if safety_backup and safety_backup.is_file() and verify_backup_integrity(safety_backup):
        shutil.copy2(safety_backup, db_path)
        wal_file.unlink(missing_ok=True)
        shm_file.unlink(missing_ok=True)
        if temp_restore:
            temp_restore.unlink(missing_ok=True)
        clear_journal(journal_path)
        logger.info("Rolled back active database to pre-restore safety snapshot")
        return

    raise RuntimeError(
        "CRITICAL: Failed to recover active database from interrupted restore. "
        "Neither staged files nor safety backup could be restored. Preserving recovery artifacts."
    )


def init_db(engine: Optional[Engine] = None) -> None:
    """Initialize database directory and verify SQLite connectivity and PRAGMAs.

    - Detects and recovers from any interrupted restore before connecting.
    - Creates parent directories safely for file-based SQLite databases.
    - Configures PRAGMA journal_mode=WAL for file-based SQLite databases.
    - Sets busy timeout and verifies foreign keys.
    - Does NOT create arbitrary application tables (Alembic migration ready).
    - Avoids logging sensitive user filesystem paths.
    """
    if engine is None:
        engine = get_engine()

    db_path_str = engine.url.database
    if db_path_str and db_path_str != ":memory:":
        db_path = Path(db_path_str)
        # Ensure parent storage directory exists
        db_path.parent.mkdir(parents=True, exist_ok=True)

        # Check for and recover any interrupted restore before connecting to SQLite!
        recover_interrupted_restore(db_path)

    with engine.connect() as conn:
        if db_path_str and db_path_str != ":memory:":
            conn.execute(text("PRAGMA journal_mode=WAL"))
            conn.execute(text("PRAGMA synchronous=NORMAL"))
        conn.execute(text("PRAGMA foreign_keys=ON"))
        conn.execute(text("PRAGMA busy_timeout=30000"))
        conn.commit()

    safe_target = get_settings().safe_database_url if db_path_str else "sqlite:///:memory:"
    logger.info("Database initialized successfully (%s)", safe_target)
