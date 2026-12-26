"""Personal API tokens for connecting MCP clients (shown once at creation)."""

from __future__ import annotations

import uuid
from datetime import timedelta

from fastapi import APIRouter, Response, status

from app.api.deps import CurrentUser, DbSession
from app.core.errors import AppError, ErrorCode
from app.db.enums import TokenKind
from app.schemas.token import ApiTokenCreate, ApiTokenCreated, ApiTokenOut
from app.services import token_service

router = APIRouter(prefix="/api/tokens", tags=["tokens"])


@router.get("", response_model=list[ApiTokenOut])
async def list_tokens(user: CurrentUser, session: DbSession):
    return await token_service.list_tokens(session, user.id)


@router.post("", response_model=ApiTokenCreated, status_code=status.HTTP_201_CREATED)
async def create_token(body: ApiTokenCreate, user: CurrentUser, session: DbSession):
    if await token_service.count_active(session, user.id) >= token_service.MAX_ACTIVE_TOKENS:
        raise AppError(ErrorCode.VALIDATION_ERROR, "Too many active tokens; revoke one first.", 422)
    ttl = timedelta(days=body.expires_in_days) if body.expires_in_days else None
    row, token = await token_service.create_token(session, user.id, TokenKind.mcp, body.name.strip(), ttl)
    return ApiTokenCreated(**ApiTokenOut.model_validate(row).model_dump(), token=token)


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_token(token_id: uuid.UUID, user: CurrentUser, session: DbSession) -> Response:
    await token_service.revoke_token(session, user.id, token_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
