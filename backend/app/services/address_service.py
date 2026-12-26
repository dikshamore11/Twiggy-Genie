"""Address book. Every query is scoped to the owning user; others' rows are 404."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode, NotFound
from app.db.models import Address
from app.schemas.address import AddressCreate, AddressUpdate
from app.services import catalog_service

MAX_ADDRESSES = 20


def _live(user_id: uuid.UUID):
    return select(Address).where(Address.user_id == user_id, Address.deleted_at.is_(None))


async def list_addresses(session: AsyncSession, user_id: uuid.UUID) -> list[Address]:
    rows = await session.execute(
        _live(user_id).order_by(Address.is_default.desc(), Address.created_at)
    )
    return list(rows.scalars())


async def get_address(session: AsyncSession, user_id: uuid.UUID, address_id: uuid.UUID) -> Address:
    addr = (await session.execute(_live(user_id).where(Address.id == address_id))).scalar_one_or_none()
    if addr is None:
        raise NotFound("Address")
    return addr


async def get_default_address(session: AsyncSession, user_id: uuid.UUID) -> Address | None:
    rows = await session.execute(
        _live(user_id).order_by(Address.is_default.desc(), Address.created_at).limit(1)
    )
    return rows.scalar_one_or_none()


async def _clear_default(session: AsyncSession, user_id: uuid.UUID) -> None:
    await session.execute(
        update(Address)
        .where(Address.user_id == user_id, Address.is_default.is_(True))
        .values(is_default=False)
    )
    await session.flush()


async def create_address(
    session: AsyncSession, user_id: uuid.UUID, data: AddressCreate, *, commit: bool = True
) -> Address:
    existing = await list_addresses(session, user_id)
    if len(existing) >= MAX_ADDRESSES:
        raise AppError(ErrorCode.VALIDATION_ERROR, f"At most {MAX_ADDRESSES} addresses.", 422)
    city = await catalog_service.resolve_city(session, data.city)
    make_default = data.is_default or not existing
    if make_default:
        await _clear_default(session, user_id)
    addr = Address(
        user_id=user_id,
        label=data.label.strip(),
        line1=data.line1.strip(),
        city=city.city,
        lat=data.lat if data.lat is not None else city.lat,
        lng=data.lng if data.lng is not None else city.lng,
        is_default=make_default,
    )
    session.add(addr)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return addr


async def update_address(
    session: AsyncSession, user_id: uuid.UUID, address_id: uuid.UUID, data: AddressUpdate
) -> Address:
    addr = await get_address(session, user_id, address_id)
    fields = data.model_fields_set
    if "label" in fields and data.label is not None:
        addr.label = data.label.strip()
    if "line1" in fields and data.line1 is not None:
        addr.line1 = data.line1.strip()
    if "city" in fields and data.city is not None:
        city = await catalog_service.resolve_city(session, data.city)
        if city.city != addr.city and data.lat is None:
            addr.lat, addr.lng = city.lat, city.lng  # move pin to the new city
        addr.city = city.city
    if data.lat is not None and data.lng is not None:
        addr.lat, addr.lng = data.lat, data.lng
    await session.commit()
    return addr


async def set_default(session: AsyncSession, user_id: uuid.UUID, address_id: uuid.UUID) -> Address:
    addr = await get_address(session, user_id, address_id)
    await _clear_default(session, user_id)
    addr.is_default = True
    await session.commit()
    return addr


async def delete_address(session: AsyncSession, user_id: uuid.UUID, address_id: uuid.UUID) -> None:
    """Soft delete (orders keep their snapshot). Promotes another address to default."""
    addr = await get_address(session, user_id, address_id)
    was_default = addr.is_default
    addr.deleted_at = datetime.now(timezone.utc)
    addr.is_default = False
    await session.flush()
    if was_default:
        nxt = await get_default_address(session, user_id)
        if nxt is not None:
            nxt.is_default = True
    await session.commit()
