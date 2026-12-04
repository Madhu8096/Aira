"""Process-level database locking using OS primitives.

Provides an exclusive, non-blocking lock to coordinate maintenance and restore
operations across distinct OS processes (sidecars, workers, CLI utilities).
Uses msvcrt.locking on Windows with fcntl fallback on POSIX.
"""

import logging
import os
from pathlib import Path
import sys
from typing import Optional

logger = logging.getLogger("aira.db.lock")


class ProcessLockError(RuntimeError):
    """Raised when an OS-level database lock cannot be acquired or manipulated."""
    pass


class ProcessDatabaseLock:
    """Exclusive, non-blocking process-level lock protecting database maintenance.

    Guarantees that only one process can execute destructive operations (like restore)
    on the target SQLite database files at any given time.
    """

    def __init__(self, lock_file_path: Path):
        self.lock_file_path = Path(lock_file_path).resolve()
        self._file: Optional[object] = None
        self._is_locked: bool = False

    @property
    def is_locked(self) -> bool:
        """Return True if the current instance successfully holds the OS lock."""
        return self._is_locked

    def acquire(self) -> None:
        """Acquire an exclusive, non-blocking OS lock.

        Raises:
            ProcessLockError: If another process or thread already holds the lock,
                              or if filesystem access is denied.
        """
        if self._is_locked:
            return

        try:
            self.lock_file_path.parent.mkdir(parents=True, exist_ok=True)
            # Open file in append/read/binary mode to avoid truncating concurrent lock attempts
            self._file = open(self.lock_file_path, "a+b")
            self._file.seek(0)

            if sys.platform == "win32":
                import msvcrt
                # Lock 1 byte from position 0 without blocking
                msvcrt.locking(self._file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)

            self._is_locked = True
            logger.debug("Acquired exclusive process lock: %s", self.lock_file_path.name)
        except (OSError, PermissionError) as exc:
            self._cleanup_file()
            logger.warning(
                "Process lock collision on '%s': another process holds the database lock (%s)",
                self.lock_file_path.name,
                type(exc).__name__,
            )
            raise ProcessLockError(
                f"Database is locked by another active process ({self.lock_file_path.name})"
            ) from exc
        except Exception as exc:
            self._cleanup_file()
            raise ProcessLockError(f"Failed to acquire process database lock: {exc}") from exc

    def release(self) -> None:
        """Release the OS lock and close file descriptors."""
        if not self._is_locked or self._file is None:
            self._cleanup_file()
            return

        try:
            self._file.seek(0)
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(self._file.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._file.fileno(), fcntl.LOCK_UN)
            logger.debug("Released process lock: %s", self.lock_file_path.name)
        except Exception as exc:
            logger.warning("Error unlocking process lock file '%s': %s", self.lock_file_path.name, exc)
        finally:
            self._is_locked = False
            self._cleanup_file()

    def _cleanup_file(self) -> None:
        if self._file is not None:
            try:
                self._file.close()
            except Exception:
                pass
            self._file = None

    def __enter__(self) -> "ProcessDatabaseLock":
        self.acquire()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.release()
