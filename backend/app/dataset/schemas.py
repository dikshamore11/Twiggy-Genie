"""Strict schemas for the raw dataset rows.

These mirror the dataset exactly (field names and types observed in the files).
`extra="forbid"` makes any unknown or renamed field a hard error, so we never
silently invent or drop fields.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ALLERGENS: tuple[str, ...] = ("dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish")
VEG_TYPES: tuple[str, ...] = ("veg", "egg", "nonveg")

Allergen = Literal["dairy", "gluten", "soy", "peanut", "tree_nut", "egg", "shellfish"]
VegType = Literal["veg", "egg", "nonveg"]

_RID = re.compile(r"^R\d{3}$")
_DID = re.compile(r"^D\d{4}$")
_HOURS = re.compile(r"^\d{2}:\d{2}-\d{2}:\d{2}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class RawRestaurant(_Strict):
    id: str
    name: str = Field(min_length=1)
    city: str = Field(min_length=1)
    cuisine: str = Field(min_length=1)
    description: str
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    rating: float = Field(ge=0, le=5)
    open_hours: str
    is_open: bool
    # README documents 1..4; data currently uses 1..3.
    price_band: int = Field(ge=1, le=4)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _RID.match(v):
            raise ValueError(f"bad restaurant id {v!r}")
        return v

    @field_validator("open_hours")
    @classmethod
    def _hours(cls, v: str) -> str:
        if not _HOURS.match(v):
            raise ValueError(f"bad open_hours {v!r}")
        return v


class RawDish(_Strict):
    id: str
    restaurant_id: str
    name: str = Field(min_length=1)
    veg_type: VegType
    jain_friendly: bool
    # README says 1..5, but the data contains 0 (430 dishes). Accept 0..5.
    spice_level: int = Field(ge=0, le=5)
    allergens: list[Allergen]
    price: int = Field(gt=0)
    prep_minutes: int = Field(gt=0)
    rating: float = Field(ge=0, le=5)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not _DID.match(v):
            raise ValueError(f"bad dish id {v!r}")
        return v

    @field_validator("restaurant_id")
    @classmethod
    def _rid(cls, v: str) -> str:
        if not _RID.match(v):
            raise ValueError(f"bad restaurant_id {v!r}")
        return v


class RawIntentProfile(_Strict):
    diet: Literal["veg", "jain", "nonveg"]
    allergens: list[Allergen]
    city: str
    budget: int | None = None


class RawIntent(_Strict):
    id: int
    profile: RawIntentProfile
    text: str
    # `expect` keys vary per intent; keep them as data, validated loosely.
    expect: dict[str, bool | int | str]
