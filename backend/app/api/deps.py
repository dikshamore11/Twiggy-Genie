"""Authentication dependency shared by REST routes (and, in Phase P3, the MCP server).

Accepted bearer credentials:
- JWT access token from /api/auth/login or /api/auth/register
- opaque API token ("tg_..."): MCP personal tokens and POST /api/eval/token tokens
The user id always comes from the verified credential, never from the request body.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import Unauthorized
from app.core.security import decode_access_token, looks_like_api_token
from app.db.models import User
from app.db.session import get_db
from app.services import token_service, user_service

DbSession = Annotated[AsyncSession, Depends(get_db)]


def bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


async def authenticate_bearer(session: AsyncSession, token: str | None) -> User:
    if not token or len(token) > 4096:
        raise Unauthorized()
    if looks_like_api_token(token):
        user = await token_service.resolve_token(session, token)
    else:
        user_id = decode_access_token(token)
        user = await user_service.get_user(session, user_id) if user_id else None
    if user is None:
        raise Unauthorized()
    return user


async def get_current_user(request: Request, session: DbSession) -> User:
    return await authenticate_bearer(session, bearer_token(request))


CurrentUser = Annotated[User, Depends(get_current_user)]


def client_ip(request: Request) -> str:
    # Behind Render/Vercel, run uvicorn with --proxy-headers so this is the real client.
    return request.client.host if request.client else "unknown"
