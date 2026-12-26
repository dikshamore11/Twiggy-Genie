"""POST /api/eval/token — competition evaluation contract (no login required)."""

from __future__ import annotations

from fastapi import APIRouter, Request, status

from app.api.deps import DbSession, client_ip
from app.config import get_settings
from app.core.errors import AppError, ErrorCode
from app.core.ratelimit import RateLimiter
from app.schemas.eval import EvalTokenRequest, EvalTokenResponse
from app.services import eval_service

router = APIRouter(prefix="/api/eval", tags=["eval"])

_limiter: RateLimiter | None = None


def get_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        _limiter = RateLimiter(get_settings().eval_token_rate_limit_per_minute, 60.0)
    return _limiter


@router.post("/token", response_model=EvalTokenResponse, status_code=status.HTTP_201_CREATED)
async def create_eval_token(body: EvalTokenRequest, request: Request, session: DbSession) -> EvalTokenResponse:
    if not get_settings().eval_token_enabled:
        raise AppError(ErrorCode.DISABLED, "Evaluation tokens are disabled.", 403)
    if not get_limiter().allow(client_ip(request)):
        raise AppError(ErrorCode.RATE_LIMITED, "Too many requests; try again shortly.", 429,
                       headers={"Retry-After": "60"})
    return EvalTokenResponse(token=await eval_service.create_eval_token(session, body))
