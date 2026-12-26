from __future__ import annotations

from pydantic import BaseModel


class CityOut(BaseModel):
    city: str
    lat: float
    lng: float
    restaurants: int
