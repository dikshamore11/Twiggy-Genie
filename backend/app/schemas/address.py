from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.common import CityName

class _LatLng(BaseModel):
    lat: float | None = Field(None, ge=-90, le=90)
    lng: float | None = Field(None, ge=-180, le=180)

    @model_validator(mode="after")
    def _both_or_neither(self):
        if (self.lat is None) != (self.lng is None):
            raise ValueError("lat and lng must be provided together")
        return self


class AddressCreate(_LatLng):
    model_config = ConfigDict(extra="forbid")

    label: str = Field("Home", min_length=1, max_length=40)
    line1: str = Field(min_length=1, max_length=300)
    city: CityName
    is_default: bool = False


class AddressUpdate(_LatLng):
    model_config = ConfigDict(extra="forbid")

    label: str | None = Field(None, min_length=1, max_length=40)
    line1: str | None = Field(None, min_length=1, max_length=300)
    city: CityName | None = None


class AddressOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    label: str
    line1: str
    city: str
    lat: float
    lng: float
    is_default: bool
    created_at: datetime
