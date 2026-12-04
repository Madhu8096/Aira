"""Setting request and response schemas."""

from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field


class SettingSet(BaseModel):
    key: str = Field(..., min_length=1, max_length=100)
    value: str = Field(...)
    value_type: str = Field("string", pattern="^(string|int|float|bool|json)$")
    category: str = Field("general", min_length=1, max_length=50)
    is_secret: bool = False


class SettingResponse(BaseModel):
    key: str
    value: str
    value_type: str
    category: str
    is_secret_ref: bool
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
