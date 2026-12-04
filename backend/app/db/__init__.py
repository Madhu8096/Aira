"""Database foundation module for Aira AI."""

from backend.app.db.backup import (
    DatabaseBackupError,
    create_database_backup,
    prune_old_backups,
    verify_backup_integrity,
)
from backend.app.db.base import Base
from backend.app.db.init_db import init_db, recover_interrupted_restore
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
from backend.app.db.session import (
    close_db,
    create_database_engine,
    get_db,
    get_db_context,
    get_engine,
    get_session_factory,
)

__all__ = [
    "Base",
    "init_db",
    "recover_interrupted_restore",
    "close_db",
    "create_database_engine",
    "get_db",
    "get_db_context",
    "get_engine",
    "get_session_factory",
    "DatabaseBackupError",
    "create_database_backup",
    "prune_old_backups",
    "verify_backup_integrity",
    "DatabaseRestoreError",
    "create_pre_restore_safety_backup",
    "prune_safety_backups",
    "restore_database_backup",
    "validate_restore_source",
    "verify_restored_database",
    "ProcessDatabaseLock",
    "ProcessLockError",
    "RestoreState",
    "RestoreJournalRecord",
    "get_restore_journal_path",
    "write_journal_atomic",
    "read_journal",
    "clear_journal",
]
