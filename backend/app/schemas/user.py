from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.schemas.common import Allergens, Budget, CityName, Diet


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    name: str = Field("", max_length=120)
    diet: Diet | None = None
    allergens: Allergens | None = None
    city: CityName | None = None
    default_budget: Budget | None = None

    @field_validator("email")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()

    @field_validator("password")
    @classmethod
    def _strength(cls, v: str) -> str:
        if v.strip() != v or not v.strip():
            raise ValueError("password must not start or end with whitespace")
        if not (any(c.isalpha() for c in v) and any(c.isdigit() for c in v)):
            raise ValueError("password must contain at least one letter and one digit")
        return v


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    name: str
    diet: str
    allergens: list[str]
    city: str | None
    default_budget: int | None
    is_eval_user: bool
    created_at: datetime

    @field_validator("diet", mode="before")
    @classmethod
    def _enum(cls, v):
        return getattr(v, "value", v)


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class ProfileUpdate(BaseModel):
    """PATCH semantics: only fields present in the body change.
    `default_budget: null` clears the budget; other fields may not be null."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(None, max_length=120)
    diet: Diet | None = None
    allergens: Allergens | None = None
    city: CityName | None = None
    default_budget: Budget | None = None
