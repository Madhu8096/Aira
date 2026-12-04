"""SQLite database backup engine for Aira AI.

Uses Python's sqlite3 Online Backup API (Connection.backup()) to produce
consistent, WAL-safe backups of active SQLite databases without table locks.
Integrity is verified post-copy, and retention policies are automatically enforced.
"""

from datetime import datetime, timezone
import logging
from pathlib import Path
import sqlite3
from typing import Optional
from sqlalchemy import Engine

from backend.app.core.config import get_settings
from backend.app.db.session import get_engine

logger = logging.getLogger("aira.db.backup")


class DatabaseBackupError(RuntimeError):
    """Raised when database backup creation, verification, or retention pruning fails."""
    pass


def verify_backup_integrity(backup_path: Path) -> bool:
    """Verify the integrity of a SQLite backup file using PRAGMA integrity_check.

    Opens the database in read-only mode using a URI filename to avoid mutating
    or locking the backup. Returns True if the check returns 'ok', False otherwise.
    """
    if not backup_path.is_file():
        return False

    conn: Optional[sqlite3.Connection] = None
    try:
        file_uri = f"file:{backup_path.resolve().as_posix()}?mode=ro"
        conn = sqlite3.connect(file_uri, uri=True, timeout=10.0)
        cursor = conn.cursor()
        cursor.execute("PRAGMA integrity_check;")
        rows = cursor.fetchall()
        cursor.close()
        return len(rows) == 1 and rows[0][0] == "ok"
    except Exception as exc:
        logger.warning("Integrity check failed for backup '%s': %s", backup_path.name, exc)
        return False
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def prune_old_backups(
    backup_dir: Path,
    max_retained: int,
    prefix: str = "aira_backup_",
) -> list[Path]:
    """Prune oldest backup files exceeding the max_retained limit.

    Only files matching the specified prefix and ending with '.db' within backup_dir
    are considered for pruning. Active database files and non-matching files are preserved.
    Returns the list of pruned file Paths.
    """
    if max_retained < 1:
        raise ValueError(f"max_retained must be >= 1, got {max_retained}")

    if not backup_dir.is_dir():
        return []

    # Find matching backup files
    backup_files = [
        p for p in backup_dir.iterdir()
        if p.is_file() and p.name.startswith(prefix) and p.name.endswith(".db")
    ]

    # Sort ascending by modification time (oldest first)
    backup_files.sort(key=lambda p: (p.stat().st_mtime, p.name))

    pruned: list[Path] = []
    excess = len(backup_files) - max_retained
    if excess > 0:
        for file_to_delete in backup_files[:excess]:
            try:
                file_to_delete.unlink(missing_ok=True)
                pruned.append(file_to_delete)
                logger.info("Pruned old database backup: %s", file_to_delete.name)
            except Exception as exc:
                logger.warning("Failed to prune backup file '%s': %s", file_to_delete.name, exc)

    return pruned


def create_database_backup(
    destination_dir: Optional[Path] = None,
    engine: Optional[Engine] = None,
    filename: Optional[str] = None,
    max_retained: Optional[int] = None,
) -> Path:
    """Create a consistent online backup of the SQLite database.

    Uses sqlite3 Connection.backup() to safely copy the database even while active
    reads and writes are occurring. Verifies backup integrity immediately after copy.
    Deletes the target file and raises DatabaseBackupError if verification fails.
    Enforces backup retention by removing the oldest backups beyond max_retained.

    Args:
        destination_dir: Directory where the backup will be saved. Defaults to BACKUP_DIR.
        engine: SQLAlchemy Engine to back up. Defaults to the global get_engine().
        filename: Optional explicit filename. Defaults to aira_backup_<UTC_TIMESTAMP>.db.
        max_retained: Maximum number of backups to keep. Defaults to MAX_BACKUPS_RETAINED.

    Returns:
        Path to the verified backup file.

    Raises:
        DatabaseBackupError: If backup creation, verification, or writing fails.
    """
    settings = get_settings()
    dest_dir = destination_dir or settings.BACKUP_DIR
    if dest_dir is None:
        raise DatabaseBackupError("No backup directory configured or provided")

    retention_limit = max_retained if max_retained is not None else settings.MAX_BACKUPS_RETAINED

    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
    except Exception as exc:
        raise DatabaseBackupError(f"Failed to create backup directory: {exc}") from exc

    target_engine = engine or get_engine()

    if filename is None:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S_%f")
        backup_filename = f"aira_backup_{timestamp}.db"
    else:
        backup_filename = filename

    target_path = dest_dir / backup_filename

    raw_conn = None
    dest_conn = None
    try:
        # Obtain underlying sqlite3 connection from SQLAlchemy connection pool
        raw_conn = target_engine.raw_connection()
        source_sqlite_conn = getattr(raw_conn, "driver_connection", None)
        if source_sqlite_conn is None:
            # Fallback for direct DBAPI connections or mocks
            source_sqlite_conn = getattr(raw_conn, "connection", raw_conn)

        dest_conn = sqlite3.connect(str(target_path), timeout=30.0)

        # Execute sqlite3 Online Backup API
        source_sqlite_conn.backup(dest_conn, pages=-1)
    except Exception as exc:
        if dest_conn is not None:
            try:
                dest_conn.close()
            except Exception:
                pass
            dest_conn = None
        target_path.unlink(missing_ok=True)
        raise DatabaseBackupError(f"Database backup failed during copy: {exc}") from exc
    finally:
        if dest_conn is not None:
            try:
                dest_conn.close()
            except Exception:
                pass
        if raw_conn is not None:
            try:
                raw_conn.close()
            except Exception:
                pass

    # Verify backup integrity
    if not verify_backup_integrity(target_path):
        target_path.unlink(missing_ok=True)
        raise DatabaseBackupError(f"Integrity check failed for backup file: {target_path.name}")

    # Enforce retention policy
    try:
        prune_old_backups(dest_dir, max_retained=retention_limit)
    except Exception as exc:
        logger.warning("Failed to enforce backup retention policy in '%s': %s", dest_dir.name, exc)

    logger.info("Database backup created successfully: %s", target_path.name)
    return target_path
