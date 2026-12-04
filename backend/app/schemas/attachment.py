"""Attachment request and response schemas."""

from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field


class AttachmentResponse(BaseModel):
    id: str
    message_id: str
    file_name: str
    file_path: str
    file_type: str
    file_size_bytes: int
    checksum_sha256: str
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AttachmentCreateInternal(BaseModel):
    message_id: str
    file_name: str = Field(..., min_length=1, max_length=255)
    file_path: str = Field(..., min_length=1, max_length=500)
    file_type: str = Field(..., min_length=1, max_length=100)
    file_size_bytes: int = Field(..., ge=1)
    checksum_sha256: str = Field(..., min_length=64, max_length=64)
