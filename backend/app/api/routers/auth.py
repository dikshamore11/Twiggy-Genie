from __future__ import annotations

from fastapi import APIRouter, status

from app.api.deps import CurrentUser, DbSession
from app.core.security import create_access_token
from app.schemas.user import AuthResponse, LoginRequest, RegisterRequest, UserOut
from app.services import user_service

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _auth_response(user) -> AuthResponse:
    tok = create_access_token(user.id)
    return AuthResponse(access_token=tok.token, expires_in=tok.expires_in, user=UserOut.model_validate(user))


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def register(body: RegisterRequest, session: DbSession) -> AuthResponse:
    return _auth_response(await user_service.register(session, body))


@router.post("/login", response_model=AuthResponse)
async def login(body: LoginRequest, session: DbSession) -> AuthResponse:
    return _auth_response(await user_service.authenticate(session, body.email, body.password))


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)
