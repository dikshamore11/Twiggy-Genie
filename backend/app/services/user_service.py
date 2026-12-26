"""Registration, authentication and profile management."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.core.security import hash_password, password_needs_rehash, verify_password
from app.db.enums import DietType
from app.db.models import User
from app.schemas.user import ProfileUpdate, RegisterRequest
from app.services import catalog_service


async def register(session: AsyncSession, data: RegisterRequest) -> User:
    city = (await catalog_service.resolve_city(session, data.city)).city if data.city else None
    user = User(
        email=data.email,
        password_hash=hash_password(data.password),
        name=data.name.strip(),
        diet=DietType(data.diet) if data.diet else DietType.nonveg,
        allergens=data.allergens or [],
        city=city,
        default_budget=data.default_budget,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise AppError(ErrorCode.EMAIL_TAKEN, "An account with this email already exists.", 409) from None
    return user


async def authenticate(session: AsyncSession, email: str, password: str) -> User:
    user = (
        await session.execute(select(User).where(User.email == email.strip().lower()))
    ).scalar_one_or_none()
    # verify_password runs a full argon2 verification even for unknown users.
    ok = verify_password(password, user.password_hash if user else None)
    if not ok or user is None or user.is_eval_user:
        raise AppError(ErrorCode.INVALID_CREDENTIALS, "Incorrect email or password.", 401)
    if password_needs_rehash(user.password_hash):  # type: ignore[arg-type]
        user.password_hash = hash_password(password)
        await session.commit()
    return user


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    return await session.get(User, user_id)


async def update_profile(session: AsyncSession, user: User, data: ProfileUpdate) -> User:
    fields = data.model_fields_set
    for f in ("name", "diet", "allergens", "city"):
        if f in fields and getattr(data, f) is None:
            raise AppError(
                ErrorCode.VALIDATION_ERROR, "Request validation failed.", 422,
                details=[{"loc": ["body", f], "msg": f"{f} cannot be null", "type": "value_error"}],
            )
    if "name" in fields:
        user.name = data.name.strip()  # type: ignore[union-attr]
    if "diet" in fields:
        user.diet = DietType(data.diet)
    if "allergens" in fields:
        user.allergens = list(data.allergens or [])
    if "city" in fields:
        user.city = (await catalog_service.resolve_city(session, data.city)).city  # type: ignore[arg-type]
    if "default_budget" in fields:
        user.default_budget = data.default_budget  # null clears it
    await session.commit()
    return user
