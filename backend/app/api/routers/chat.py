"""M4: Genie chat endpoint."""

from __future__ import annotations

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import CurrentUser, DbSession
from app.core.errors import AppError, ErrorCode
from app.core.ratelimit import RateLimiter
from app.services.agent import genie

router = APIRouter(prefix="/api", tags=["genie"])
_limiter = RateLimiter(30, 60.0)  # per user


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=1000)
    session_id: uuid.UUID | None = None


@router.post("/chat")
async def chat(body: ChatRequest, user: CurrentUser, session: DbSession):
    if not _limiter.allow(str(user.id)):
        raise AppError(ErrorCode.RATE_LIMITED, "Too many messages; try again shortly.", 429,
                       headers={"Retry-After": "60"})
    return await genie.chat(session, user, body.message, body.session_id)
