# Aira AI — SQLite Database Restore & Recovery Guide

## Overview

Aira AI employs a local-first, privacy-focused SQLite architecture with Write-Ahead Logging (`WAL`) mode enabled. This document details the hardened restore engine, transaction journal, startup crash recovery mechanisms, OS process-level locking, safety backup retention, atomic replacement semantics, and manual disaster recovery workflows.

---

## 1. Hardened Architecture & Reliability Principles

The restore and recovery engine (`backend/app/db/restore.py`, `backend/app/db/journal.py`, `backend/app/db/lock.py`, and `backend/app/db/init_db.py`) is engineered to withstand abrupt operating system crashes, power interruptions, multi-process contention, and hardware failures on Windows 11.

Key reliability principles:
1. **Durable Transaction Journaling**: Every state change during restoration is written atomically to `.aira_restore_journal.json` using `fsync` and atomic rename.
2. **Startup Crash Recovery**: On application launch, `init_db()` inspects the restore journal and directory state *before* establishing SQLite connections, preventing the creation of blank databases if a previous restore crashed mid-flight.
3. **Cross-Process Coordination**: In addition to process-internal threading locks, the engine acquires an exclusive, non-blocking OS lock (`.aira_database.lock`) via Windows `msvcrt.locking`.
4. **Mandatory Safety Pre-Backup with Retention Bounds**: Captures an online snapshot (`aira_pre_restore_*.db`) prior to any file moves, while maintaining a bounded retention policy (`MAX_PRE_RESTORE_BACKUPS=3`) that never deletes the only known-good recovery snapshot.
5. **Atomic Same-Volume Staging**: All file moves execute via `os.replace()` on the same disk volume, avoiding non-atomic copy-and-delete fallbacks.
6. **Robust Rollback Protection**: If automated rollback fails, all staging files and safety backups are preserved, and the journal remains in `ROLLBACK_REQUIRED` state.
7. **Strict Path Security**: Enforces mandatory backup directory boundary checks, rejects symlink escapes, and sanitizes exception logging to prevent user profile directory leaks.

---

## 2. Restore Lifecycle & Journal States

```
[Candidate Backup]
       │
       ▼
1. validate_restore_source()
       │ (Existence, regular file, non-empty, supported extension,
       │  backup_dir containment, symlink escape checks, PRAGMA integrity_check)
       ▼
2. Acquire ProcessDatabaseLock (.aira_database.lock) + _restore_lock
       │
       ▼
3. create_pre_restore_safety_backup() (aira_pre_restore_*.db)
       │
       ▼
4. Journal State: PREPARED (.aira_restore_journal.json)
       │
       ▼
5. close_db() & engine.dispose()
       │
       ▼
6. Copy source -> temporary staging (.restore_tmp_*.db) & verify integrity
       │
       ▼
7. os.replace(wal, staging_wal) & os.replace(shm, staging_shm)
   Journal State: WAL_SHM_STAGED
       │
       ▼
8. os.replace(active_db, staging_orig)
   Journal State: ORIGINAL_STAGED
       │
       ▼
9. os.replace(temp_restore, active_db)
   Journal State: RESTORE_INSTALLED
       │
       ▼
10. verify_restored_database(active_db)
    Journal State: VERIFIED
       │
   ┌───┴────────────────────────────────────────┐
   ▼                                            ▼
[SUCCESS]                                    [FAILURE]
Journal State: COMMITTED                     Journal State: ROLLBACK_REQUIRED
Clean up staging files (.orig_*.bak).        Revert .orig_*.bak -> active_db via os.replace.
prune_safety_backups(max_retained=3).        (If staging fails, copy safety backup).
clear_journal().                             If rollback fails: preserve all artifacts!
Release locks & reinitialize engine.         Release locks & raise DatabaseRestoreError.
```

---

## 3. Startup Crash Recovery Sequence

When Aira AI launches, `init_db()` executes `recover_interrupted_restore()` **before** allowing SQLAlchemy or SQLite to touch the database:

1. **Journal Inspection**:
   - Checks if `.<DATABASE_NAME>_restore_journal.json` exists.
   - Reads the recorded `state`:
     - `COMMITTED`: Removes orphan staging files and clears journal.
     - `PREPARED`: Cleans temporary restore file and clears journal (active DB was never moved).
     - `WAL_SHM_STAGED`: Replaces staged WAL/SHM files back to active filenames; clears journal.
     - `ORIGINAL_STAGED`: Active DB was moved to staging; replaces `.orig_*.bak` back to active DB; restores WAL/SHM; verifies integrity; clears journal.
     - `RESTORE_INSTALLED` / `VERIFIED`: If active DB passes integrity check and state was `VERIFIED`, commits; otherwise rolls back to `.orig_*.bak` or safety backup.
     - `ROLLBACK_REQUIRED`: Executes rollback from `.orig_*.bak` or verified safety snapshot.
2. **Orphan Staging Detection (Journal Missing/Corrupt)**:
   - If active DB is missing or 0 bytes, but orphan `*.orig_*.bak` files exist:
     - Scans for the newest verified `.orig_*.bak` and restores it to `aira.db`.
     - Replaces matching `orig_wal_*.bak` and `orig_shm_*.bak`.
     - If no valid `.orig_*.bak` is found, checks for the newest verified `aira_pre_restore_*.db` in `BACKUP_DIR`.
   - **Data Loss Prevention**: If recovery artifacts exist but cannot be restored, `init_db()` **aborts startup with a critical error**. It *never* allows SQLite to silently create an empty database over lost user data.

---

## 4. Multi-Process Locking Model

### Architecture
- **In-Process Lock**: `threading.Lock` protects against concurrent threads in the same sidecar process.
- **Process-Level Lock**: `ProcessDatabaseLock` uses an OS-level lock file (`.<DATABASE_NAME>.lock`) adjacent to the database file.
- On Windows, it invokes `msvcrt.locking(fileno, msvcrt.LK_NBLCK, 1)` to non-blockingly lock 1 byte.
- On POSIX, it falls back to `fcntl.flock(fileno, fcntl.LOCK_EX | fcntl.LOCK_NB)`.

### Stale Lock Handling
Because `msvcrt.locking` associates the lock with the OS kernel file table entry of the open handle:
- If a process terminates abnormally or crashes, **Windows automatically closes the handle and releases the lock**.
- The physical existence of `.<DATABASE_NAME>.lock` on disk does not prevent subsequent processes from locking it.

### Single-Process Architecture Assumption & Coordination Limitations
- **Single-Process Application Model**: Aira AI's backend is architected as a local desktop sidecar dedicated to a single Tauri frontend process.
- **Scope of `ProcessDatabaseLock`**: `ProcessDatabaseLock` (`.<DATABASE_NAME>.lock`) protects **destructive maintenance operations** (such as `restore_database_backup`). It prevents two concurrent restore operations from interfering with each other across different OS processes.
- **Ordinary Reads and Writes are NOT Gated by `ProcessDatabaseLock`**: Standard application read/write sessions (`get_db()`, `get_engine()`) **do not** acquire or check `ProcessDatabaseLock`. They operate independently using SQLite's built-in multithreading and WAL concurrency protocols (`check_same_thread=False`, `timeout=30.0`, `busy_timeout=30000`).
- **Behavior When a Second Instance Runs**:
  - If a second Aira AI application instance is launched, both instances can concurrently read and write to the SQLite database under SQLite WAL mode rules. SQLite's internal page locks and busy handler manage write contention.
  - However, if an instance initiates a **database restore** while another instance holds open read/write SQLite connections:
    - On Windows, file replacement fails with `PermissionError: [WinError 32] The process cannot access the file because it is being used by another process` because open handles lock the file table.
    - The restore engine catches this error, safely aborts, executes an automated rollback to preserve original data, and leaves the database intact.
    - Ordinary reads and writes are therefore **not** serialized by `ProcessDatabaseLock`, and running multiple sidecar instances during restore is explicitly unsupported.

---

## 5. Safety Backup Retention Policy

Pre-restore safety backups (`aira_pre_restore_*.db`) are managed independently from routine backups (`aira_backup_*.db`):

- **Naming Convention**: Safety snapshots are named `aira_pre_restore_<TIMESTAMP>_<UUID_SUFFIX>.db` (e.g. `aira_pre_restore_20261128_120000_123456_a1b2c3.db`). The 6-character random hex suffix prevents collisions when multiple safety backups are created in rapid succession.
- **Configuration**: Controlled by `MAX_PRE_RESTORE_BACKUPS` (defaults to 3, validated $\ge 1$).
- **Integrity Screening**: Every safety backup is verified before retention evaluation.
- **Minimum Guarantee**: `prune_safety_backups()` **never prunes below 1 verified safety backup**.
- **Active Lock Protection**: Safety backups referenced by an in-flight restore transaction journal are exempt from pruning.

---

## 6. Atomic File Replacement & Durability Guarantees

### Same-Volume Replacement on Windows
- **Volume Colocation**: Temporary staging files (`.restore_tmp_<UUID>.db`) and holding files (`.orig_<UUID>.bak`) are created in the same directory as the target database (`target_dir`).
- **`os.replace()`**: On Windows NTFS/ReFS, `os.replace()` invokes `MoveFileExW(..., MOVEFILE_REPLACE_EXISTING)`. This guarantees atomic pointer replacement on the same volume without falling back to non-atomic copy-and-delete operations. Cross-volume staging is strictly avoided.
- **Stale WAL Prevention**: Moving `aira.db-wal` and `aira.db-shm` into staging prior to active database replacement prevents SQLite from executing old WAL log replay over the restored database.

### Directory Metadata Durability Limitation (Windows vs. POSIX)
- **Journal Write Durability**: In `backend/app/db/journal.py`, `write_journal_atomic` flushes the file descriptor to physical disk buffers via `os.fsync(f.fileno())` before renaming the file with `os.replace()`.
- **Windows NTFS Behavior**: On Windows, the NTFS transactional journal and driver handle directory entry metadata updates during `MoveFileExW`. Windows filesystems do not support calling `fsync()` on directory handles.
- **POSIX Limitation**: On POSIX operating systems, achieving full crash consistency after power failure strictly requires calling `fsync()` on the parent directory's file descriptor after file creation or rename. In Aira AI's current Python implementation, parent directory sync is not executed. In the event of a sudden, catastrophic power loss on POSIX filesystems, directory pointer updates could theoretically experience loss or delay, whereas Windows NTFS handles this via filesystem-level journaling.

---

## 7. Rollback Failure & Manual Recovery Procedures

### Automated Rollback Failure Behavior
If automated rollback encounters an unrecoverable disk error or permanent permission barrier:
1. `record.state` is persisted as `ROLLBACK_REQUIRED`.
2. All `.orig_*.bak`, `.orig_wal_*.bak`, and `aira_pre_restore_*.db` files are preserved.
3. Temporary restore files (`.restore_tmp_*`) are cleaned up.
4. The system raises `DatabaseRestoreError` with sanitized error details and directs the user to manual recovery.

### Manual Recovery Steps
If manual recovery is ever required:
1. Ensure all Aira AI processes are terminated (`taskkill /F /IM aira*`).
2. Navigate to the application data directory (`%LOCALAPPDATA%\AiraAI\` or workspace `data/`).
3. Locate the latest verified pre-restore backup in `backups/`:
   ```powershell
   # Verify integrity offline
   sqlite3 "C:\Users\<user>\AppData\Local\AiraAI\backups\aira_pre_restore_<TIMESTAMP>.db" "PRAGMA integrity_check;"
   ```
4. If integrity returns `ok`:
   - Delete any orphan `aira.db-wal` and `aira.db-shm` files in the data directory.
   - Delete any `.aira_restore_journal.json` file.
   - Copy the verified safety backup to `aira.db`:
     ```powershell
     Copy-Item "backups\aira_pre_restore_<TIMESTAMP>.db" -Destination "aira.db" -Force
     ```
5. Restart Aira AI.

---

## 8. Logging & Security Controls

- **Path Sanitization**: `sanitize_error_message()` scans exception outputs and masks Windows drive paths (`C:\Users\...`) to `<PATH>` or `<APP_DATA_DIR>`, preventing local username disclosure.
- **No Public Endpoints**: Restore functions remain strictly internal; no HTTP endpoints or network hooks expose recovery mechanics.
- **Symlink Protection**: `validate_restore_source()` verifies that symlinks cannot target directories outside `BACKUP_DIR`.
