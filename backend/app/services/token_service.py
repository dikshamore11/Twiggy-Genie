"""Opaque bearer tokens (MCP personal tokens and eval tokens). Only hashes are stored."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import NotFound
from app.core.security import hash_api_token, new_api_token
from app.db.enums import TokenKind
from app.db.models import ApiToken, User

MAX_ACTIVE_TOKENS = 20


async def create_token(
    session: AsyncSession, user_id: uuid.UUID, kind: TokenKind, name: str,
    ttl: timedelta | None, *, commit: bool = True,
) -> tuple[ApiToken, str]:
    t = new_api_token(kind.value)
    row = ApiToken(
        user_id=user_id, kind=kind, name=name, token_prefix=t.prefix, token_hash=t.token_hash,
        expires_at=(datetime.now(timezone.utc) + ttl) if ttl else None,
    )
    session.add(row)
    if commit:
        await session.commit()
    else:
        await session.flush()
    return row, t.token


async def list_tokens(session: AsyncSession, user_id: uuid.UUID) -> list[ApiToken]:
    rows = await session.execute(
        select(ApiToken).where(ApiToken.user_id == user_id).order_by(ApiToken.created_at.desc())
    )
    return list(rows.scalars())


async def count_active(session: AsyncSession, user_id: uuid.UUID) -> int:
    now = datetime.now(timezone.utc)
    return sum(
        1 for t in await list_tokens(session, user_id)
        if t.revoked_at is None and (t.expires_at is None or t.expires_at > now)
    )


async def revoke_token(session: AsyncSession, user_id: uuid.UUID, token_id: uuid.UUID) -> None:
    res = await session.execute(
        update(ApiToken)
        .where(ApiToken.id == token_id, ApiToken.user_id == user_id, ApiToken.revoked_at.is_(None))
        .values(revoked_at=datetime.now(timezone.utc))
        .returning(ApiToken.id)
    )
    if res.scalar_one_or_none() is None:
        exists = (await session.execute(
            select(ApiToken.id).where(ApiToken.id == token_id, ApiToken.user_id == user_id)
        )).scalar_one_or_none()
        if exists is None:
            raise NotFound("Token")
    await session.commit()


async def resolve_token(session: AsyncSession, raw: str) -> User | None:
    """Return the user for a live (not revoked, not expired) token and record its use."""
    now = datetime.now(timezone.utc)
    res = await session.execute(
        update(ApiToken)
        .where(
            ApiToken.token_hash == hash_api_token(raw),
            ApiToken.revoked_at.is_(None),
            (ApiToken.expires_at.is_(None)) | (ApiToken.expires_at > now),
        )
        .values(last_used_at=now)
        .returning(ApiToken.user_id)
    )
    user_id = res.scalar_one_or_none()
    if user_id is None:
        await session.rollback()
        return None
    await session.commit()
    return await session.get(User, user_id)
