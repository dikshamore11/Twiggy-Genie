"""Catalog lookups needed by the profile layer (cities and their centres)."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.db.models import Restaurant
from app.domain.normalize import normalize_city


@dataclass(frozen=True)
class CityInfo:
    city: str
    lat: float
    lng: float
    restaurants: int


async def list_cities(session: AsyncSession) -> list[CityInfo]:
    """Cities present in the catalog; centre = mean of its restaurants' coordinates."""
    rows = await session.execute(
        select(Restaurant.city, func.avg(Restaurant.lat), func.avg(Restaurant.lng), func.count())
        .group_by(Restaurant.city)
        .order_by(Restaurant.city)
    )
    return [CityInfo(c, round(float(lat), 5), round(float(lng), 5), int(n)) for c, lat, lng, n in rows]


async def resolve_city(session: AsyncSession, value: str, field: str = "city") -> CityInfo:
    cities = {c.city: c for c in await list_cities(session)}
    try:
        name = normalize_city(value, set(cities))
    except ValueError as e:
        raise AppError(
            ErrorCode.VALIDATION_ERROR, "Request validation failed.", 422,
            details=[{"loc": ["body", field], "msg": str(e), "type": "value_error"}],
        ) from None
    return cities[name]
