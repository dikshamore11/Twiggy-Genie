from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ApiTokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field("MCP client", min_length=1, max_length=80)
    expires_in_days: int | None = Field(None, ge=1, le=365)


class ApiTokenOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    kind: str
    token_prefix: str
    created_at: datetime
    last_used_at: datetime | None
    expires_at: datetime | None
    revoked_at: datetime | None

    @field_validator("kind", mode="before")
    @classmethod
    def _enum(cls, v):
        return getattr(v, "value", v)


class ApiTokenCreated(ApiTokenOut):
    token: str  # plaintext, returned once
