"""Attachment service for safe file upload, checksum verification, and cleanup."""

from datetime import datetime, timezone, timedelta
import hashlib
import logging
import os
from pathlib import Path
from typing import Optional, Sequence
import uuid
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.config import get_settings
from backend.app.models.attachment import Attachment
from backend.app.schemas.attachment import AttachmentCreateInternal

logger = logging.getLogger("aira.services.attachment")

# Whitelisted permitted MIME types
ALLOWED_MIME_TYPES = {
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
    "application/pdf",
    "text/plain",
    "text/markdown",
    "application/json",
}

MAX_FILE_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB


class AttachmentServiceError(RuntimeError):
    """Raised when attachment validation, write, or deletion fails."""
    pass


class AttachmentService:
    """Manages file storage, checksums, uploads, and physical file deletion."""

    def __init__(self, session: Session, base_dir: Optional[Path] = None):
        self.session = session
        settings = get_settings()
        self.base_dir = (base_dir or (settings.DATA_DIR / "attachments")).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def save_attachment(
        self,
        message_id: str,
        file_name: str,
        content_bytes: bytes,
        mime_type: str,
    ) -> Attachment:
        """Validate, calculate SHA-256, save file physically, and record metadata."""
        if not content_bytes:
            raise AttachmentServiceError("File content cannot be empty")

        if len(content_bytes) > MAX_FILE_SIZE_BYTES:
            raise AttachmentServiceError(
                f"File size {len(content_bytes)} bytes exceeds limit of {MAX_FILE_SIZE_BYTES} bytes"
            )

        clean_mime = mime_type.lower().strip()
        if clean_mime not in ALLOWED_MIME_TYPES:
            raise AttachmentServiceError(
                f"Unsupported MIME type '{clean_mime}'. Allowed: {sorted(ALLOWED_MIME_TYPES)}"
            )

        # Sanitize filename
        safe_name = Path(file_name).name
        if not safe_name or ".." in file_name or "/" in file_name or "\\" in file_name:
            safe_name = "upload.bin"

        # Calculate SHA-256
        checksum = hashlib.sha256(content_bytes).hexdigest()

        # Date-based partitioning
        now = datetime.now(timezone.utc)
        partition = f"{now.year}/{now.month:02d}"
        target_dir = self.base_dir / partition
        target_dir.mkdir(parents=True, exist_ok=True)

        file_uuid = uuid.uuid4().hex[:12]
        stored_filename = f"{file_uuid}_{safe_name}"
        full_path = (target_dir / stored_filename).resolve()

        # Guard against path traversal
        try:
            full_path.relative_to(self.base_dir)
        except ValueError:
            raise AttachmentServiceError("Invalid path traversal detected in attachment filename")

        full_path.write_bytes(content_bytes)

        # Relative POSIX path stored in database
        relative_path = f"{partition}/{stored_filename}".replace("\\", "/")

        record = Attachment(
            message_id=message_id,
            file_name=safe_name,
            file_path=relative_path,
            file_type=clean_mime,
            file_size_bytes=len(content_bytes),
            checksum_sha256=checksum,
        )
        self.session.add(record)
        self.session.flush()
        return record

    def delete_attachment(self, attachment_id: str) -> bool:
        """Physically delete file from disk and remove database record."""
        record = self.session.get(Attachment, attachment_id)
        if record is None:
            return False

        full_path = (self.base_dir / record.file_path).resolve()
        # Verify target is inside base_dir before deletion
        try:
            full_path.relative_to(self.base_dir)
            if full_path.is_file():
                full_path.unlink(missing_ok=True)
                logger.info("Physically deleted attachment file: %s", full_path.name)
        except Exception as exc:
            logger.warning("Error deleting physical attachment file '%s': %s", full_path, exc)

        self.session.delete(record)
        self.session.flush()
        return True

    def cleanup_orphaned_files(self, max_age_hours: int = 24) -> list[str]:
        """Scan attachments directory and unlink files not referenced in database."""
        active_paths = set(self.session.scalars(select(Attachment.file_path)).all())
        unlinked = []
        now = datetime.now(timezone.utc)
        threshold = now - timedelta(hours=max_age_hours)

        for root, _, files in os.walk(self.base_dir):
            for file in files:
                file_path = Path(root) / file
                rel_posix = file_path.relative_to(self.base_dir).as_posix()
                if rel_posix not in active_paths:
                    # Check file modification time
                    mtime = datetime.fromtimestamp(file_path.stat().st_mtime, tz=timezone.utc)
                    if mtime < threshold:
                        try:
                            file_path.unlink(missing_ok=True)
                            unlinked.append(rel_posix)
                            logger.info("Unlinked orphaned attachment file: %s", rel_posix)
                        except Exception as exc:
                            logger.warning("Could not unlink orphan file '%s': %s", rel_posix, exc)

        return unlinked
