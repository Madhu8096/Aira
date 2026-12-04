"""Memory request and response schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class MemoryCreate(BaseModel):
    conversation_id: Optional[str] = Field(None, max_length=36)
    category: str = Field(..., min_length=1, max_length=50)
    content: str = Field(..., min_length=1)
    importance_score: float = Field(1.0, ge=0.0, le=10.0)
    expires_at: Optional[datetime] = None


class MemoryUpdate(BaseModel):
    category: Optional[str] = Field(None, min_length=1, max_length=50)
    content: Optional[str] = Field(None, min_length=1)
    importance_score: Optional[float] = Field(None, ge=0.0, le=10.0)
    is_active: Optional[bool] = None
    expires_at: Optional[datetime] = None


class MemoryResponse(BaseModel):
    id: str
    conversation_id: Optional[str] = None
    category: str
    content: str
    importance_score: float
    is_active: bool
    expires_at: Optional[datetime] = None
    last_recalled_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
