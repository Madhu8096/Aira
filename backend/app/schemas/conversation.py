"""Conversation request and response schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class ConversationBase(BaseModel):
    title: str = Field("New Conversation", min_length=1, max_length=255)
    profile_id: Optional[str] = Field(None, max_length=36)
    is_pinned: bool = False
    is_archived: bool = False


class ConversationCreate(BaseModel):
    title: Optional[str] = Field("New Conversation", min_length=1, max_length=255)
    profile_id: Optional[str] = Field(None, max_length=36)


class ConversationUpdate(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=255)
    profile_id: Optional[str] = Field(None, max_length=36)
    is_pinned: Optional[bool] = None
    is_archived: Optional[bool] = None


class ConversationResponse(ConversationBase):
    id: str
    last_message_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime
    deleted_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
