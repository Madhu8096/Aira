"""Profile request and response schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class ProfileBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    avatar_path: Optional[str] = Field(None, max_length=255)
    system_prompt: str = Field(..., min_length=1)
    default_model: str = Field(..., min_length=1, max_length=100)
    temperature: float = Field(0.7, ge=0.0, le=2.0)
    is_default: bool = False


class ProfileCreate(ProfileBase):
    pass


class ProfileUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    avatar_path: Optional[str] = Field(None, max_length=255)
    system_prompt: Optional[str] = Field(None, min_length=1)
    default_model: Optional[str] = Field(None, min_length=1, max_length=100)
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0)
    is_default: Optional[bool] = None


class ProfileResponse(ProfileBase):
    id: str
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
