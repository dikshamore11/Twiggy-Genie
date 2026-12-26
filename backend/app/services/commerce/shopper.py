"""The shopper context every commerce operation runs with.

The user id always comes from the verified bearer token. Diet and allergens come
from the stored profile; a chat session may only *add* restrictions (extra
allergens, a lower spending cap), never remove them.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Address, User
from app.domain.normalize import normalize_allergens
from app.services import address_service, catalog_service


@dataclass(frozen=True)
class SessionConstraints:
    """Extra, tightening-only constraints stated in a conversation."""

    allergens: tuple[str, ...] = ()
    max_total: int | None = None

    @classmethod
    def from_json(cls, data: dict | None) -> "SessionConstraints":
        data = data or {}
        try:
            allergens = tuple(normalize_allergens(list(data.get("allergens") or [])))
        except ValueError:
            allergens = ()
        mt = data.get("max_total")
        return cls(allergens=allergens, max_total=int(mt) if isinstance(mt, (int, float)) and mt > 0 else None)


@dataclass
class Shopper:
    user: User
    diet: str
    allergens: tuple[str, ...]
    city: str | None
    lat: float | None
    lng: float | None
    address: Address | None
    budget: int | None
    max_total: int | None = None
    constraints: SessionConstraints = field(default_factory=SessionConstraints)

    @property
    def user_id(self) -> uuid.UUID:
        return self.user.id

    @property
    def spending_cap(self) -> int | None:
        return self.max_total


async def load_shopper(
    session: AsyncSession, user: User, constraints: SessionConstraints | None = None
) -> Shopper:
    constraints = constraints or SessionConstraints()
    address = await address_service.get_default_address(session, user.id)
    lat = lng = None
    city = user.city
    if address is not None:
        lat, lng, city = address.lat, address.lng, address.city
    elif user.city:
        cities = {c.city: c for c in await catalog_service.list_cities(session)}
        c = cities.get(user.city)
        if c:
            lat, lng = c.lat, c.lng
    allergens = tuple(dict.fromkeys([*(user.allergens or []), *constraints.allergens]))
    return Shopper(
        user=user,
        diet=getattr(user.diet, "value", user.diet),
        allergens=allergens,
        city=city,
        lat=lat,
        lng=lng,
        address=address,
        budget=user.default_budget,
        max_total=constraints.max_total,
        constraints=constraints,
    )
