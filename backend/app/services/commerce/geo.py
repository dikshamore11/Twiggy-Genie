"""Distance and delivery-time maths.

Delivery ETA = prep_minutes + travel time from the restaurant's lat/lng to the
user's address (dataset README). Travel time = haversine distance x road factor
at an average rider speed (both configurable).
"""

from __future__ import annotations

import math

from app.config import get_settings

_EARTH_RADIUS_KM = 6371.0088


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * _EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def travel_minutes(distance_km: float) -> int:
    s = get_settings()
    road_km = distance_km * s.road_distance_factor
    return max(1, math.ceil(road_km / s.delivery_speed_kmph * 60))


def eta_minutes(prep_minutes: int, distance_km: float) -> int:
    return int(prep_minutes) + travel_minutes(distance_km)
