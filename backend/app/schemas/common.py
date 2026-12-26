"""Reusable validated field types."""

from __future__ import annotations

from typing import Annotated, Any

from pydantic import BeforeValidator, Field

from app.domain.normalize import normalize_allergens, normalize_diet


def _diet(v: Any) -> str:
    if not isinstance(v, str):
        raise ValueError("diet must be a string")
    return normalize_diet(v)


def _allergens(v: Any) -> list[str]:
    if v is None:
        return []
    if isinstance(v, str):  # tolerate "peanuts, dairy"
        v = [p for p in v.split(",") if p.strip()]
    if not isinstance(v, list):
        raise ValueError("allergens must be a list of strings")
    if len(v) > 20:
        raise ValueError("at most 20 allergens")
    out = normalize_allergens(v)
    if len(out) > 20:  # "nuts" expands to two
        raise ValueError("at most 20 allergens")
    return out


def _city(v: Any) -> str:
    if not isinstance(v, str) or not v.strip():
        raise ValueError("city must be a non-empty string")
    return v.strip()


Diet = Annotated[str, BeforeValidator(_diet)]
Allergens = Annotated[list[str], BeforeValidator(_allergens)]
# Checked against the catalog's cities in the service layer (needs the DB).
CityName = Annotated[str, BeforeValidator(_city), Field(max_length=64)]
Budget = Annotated[int, Field(ge=1, le=100_000)]
