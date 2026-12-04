"""Message request and response schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class MessageCreate(BaseModel):
    client_message_id: Optional[str] = Field(None, max_length=36)
    parent_id: Optional[str] = Field(None, max_length=36)
    role: str = Field("user", pattern="^(user|assistant|system|tool)$")
    content: str = Field("", max_length=1000000)
    model: Optional[str] = Field(None, max_length=100)


class ChatRequest(BaseModel):
    """Schema for chat generation endpoint."""
    content: str = Field(..., min_length=1)
    client_message_id: str = Field(..., min_length=1, max_length=36)
    model: Optional[str] = Field(None, max_length=100)
    temperature: Optional[float] = Field(0.7, ge=0.0, le=2.0)


class MessageResponse(BaseModel):
    id: str
    conversation_id: str
    parent_id: Optional[str] = None
    client_message_id: Optional[str] = None
    role: str
    content: str
    status: str
    model: Optional[str] = None
    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    latency_ms: Optional[float] = None
    finish_reason: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
