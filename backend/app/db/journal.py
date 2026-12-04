"""Durable restore transaction journal for crash consistency and recovery.

Tracks each transition of the database restore lifecycle to disk atomically:
- PREPARED: Safety backup created and verified; staging paths generated.
- WAL_SHM_STAGED: Active WAL and SHM files safely moved to temporary staging.
- ORIGINAL_STAGED: Active database file safely moved to staging.
- RESTORE_INSTALLED: Candidate restore file installed as active database via atomic replacement.
- VERIFIED: Restored database passed post-replacement SQLite integrity check.
- COMMITTED: Restore operation fully committed; staging artifacts unlinked.
- ROLLBACK_REQUIRED: Restoration failed; automated or manual rollback required.
"""

from dataclasses import asdict, dataclass
from enum import Enum
import json
import logging
import os
from pathlib import Path
from typing import Any, Optional
import uuid

logger = logging.getLogger("aira.db.journal")


class RestoreState(str, Enum):
    """State of a database restore operation."""
    PREPARED = "PREPARED"
    WAL_SHM_STAGED = "WAL_SHM_STAGED"
    ORIGINAL_STAGED = "ORIGINAL_STAGED"
    RESTORE_INSTALLED = "RESTORE_INSTALLED"
    VERIFIED = "VERIFIED"
    COMMITTED = "COMMITTED"
    ROLLBACK_REQUIRED = "ROLLBACK_REQUIRED"


@dataclass
class RestoreJournalRecord:
    """Serializable record describing the state and files of an in-flight restore."""
    operation_id: str
    state: str
    target_db_path: str
    candidate_restore_path: str
    safety_backup_path: Optional[str]
    timestamp: str
    temp_restore_path: Optional[str] = None
    staging_orig_path: Optional[str] = None
    staging_wal_path: Optional[str] = None
    staging_shm_path: Optional[str] = None
    moved_orig: bool = False
    moved_wal: bool = False
    moved_shm: bool = False
    verified: bool = False
    error_message: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "RestoreJournalRecord":
        return cls(
            operation_id=data["operation_id"],
            state=data["state"],
            target_db_path=data["target_db_path"],
            candidate_restore_path=data["candidate_restore_path"],
            safety_backup_path=data.get("safety_backup_path"),
            timestamp=data["timestamp"],
            temp_restore_path=data.get("temp_restore_path"),
            staging_orig_path=data.get("staging_orig_path"),
            staging_wal_path=data.get("staging_wal_path"),
            staging_shm_path=data.get("staging_shm_path"),
            moved_orig=data.get("moved_orig", False),
            moved_wal=data.get("moved_wal", False),
            moved_shm=data.get("moved_shm", False),
            verified=data.get("verified", False),
            error_message=data.get("error_message"),
        )


def get_restore_journal_path(target_db_path: Path) -> Path:
    """Return the designated journal file path adjacent to the active database."""
    resolved_target = Path(target_db_path).resolve()
    return resolved_target.parent / f".{resolved_target.name}_restore_journal.json"


def write_journal_atomic(journal_path: Path, record: RestoreJournalRecord) -> None:
    """Persist the restore transaction journal atomically to disk.

    Writes to a temporary sibling file, flushes to OS buffers (fsync), and renames
    atomically via os.replace() to guarantee crash resistance.
    """
    journal_path = Path(journal_path).resolve()
    journal_path.parent.mkdir(parents=True, exist_ok=True)

    temp_journal = journal_path.parent / f".{journal_path.name}.tmp_{uuid.uuid4().hex}"
    data = record.to_dict()

    try:
        with open(temp_journal, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.flush()
            try:
                os.fsync(f.fileno())
            except OSError:
                pass

        # Atomic replacement on same volume
        os.replace(temp_journal, journal_path)
    except Exception as exc:
        temp_journal.unlink(missing_ok=True)
        logger.error("Failed to write restore journal atomically to '%s': %s", journal_path.name, exc)
        raise


def read_journal(journal_path: Path) -> Optional[RestoreJournalRecord]:
    """Read and parse the restore journal if it exists.

    Returns None if the journal does not exist. Raises ValueError on corrupted JSON.
    """
    journal_path = Path(journal_path).resolve()
    if not journal_path.is_file():
        return None

    try:
        with open(journal_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return RestoreJournalRecord.from_dict(data)
    except Exception as exc:
        logger.warning("Corrupt or unreadable restore journal at '%s': %s", journal_path.name, exc)
        raise


def clear_journal(journal_path: Path) -> None:
    """Safely unlink the restore journal file upon successful completion."""
    try:
        Path(journal_path).unlink(missing_ok=True)
    except Exception as exc:
        logger.warning("Failed to unlink journal file '%s': %s", Path(journal_path).name, exc)
