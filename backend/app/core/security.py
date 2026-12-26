"""Password hashing (argon2id), JWT access tokens, and opaque API tokens."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

from app.config import get_settings

# ------------------------------------------------------------------ passwords
_hasher = PasswordHasher()  # argon2id with library-recommended parameters
# Used to equalise timing when the account doesn't exist (no user enumeration).
_DUMMY_HASH = _hasher.hash(secrets.token_urlsafe(16))


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    try:
        return _hasher.verify(password_hash or _DUMMY_HASH, password) and password_hash is not None
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def password_needs_rehash(password_hash: str) -> bool:
    return _hasher.check_needs_rehash(password_hash)


# ------------------------------------------------------------------ JWT
_JWT_ALG = "HS256"


@dataclass(frozen=True)
class AccessToken:
    token: str
    expires_in: int  # seconds


def create_access_token(user_id: uuid.UUID, *, now: datetime | None = None) -> AccessToken:
    s = get_settings()
    now = now or datetime.now(timezone.utc)
    ttl = s.jwt_access_ttl_minutes * 60
    payload = {
        "sub": str(user_id),
        "type": "access",
        "iss": s.jwt_issuer,
        "aud": s.jwt_audience,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(seconds=ttl)).timestamp()),
        "jti": secrets.token_urlsafe(12),
    }
    return AccessToken(jwt.encode(payload, s.jwt_secret, algorithm=_JWT_ALG), ttl)


def decode_access_token(token: str) -> uuid.UUID | None:
    """Return the user id for a valid access token, else None."""
    s = get_settings()
    try:
        payload = jwt.decode(
            token, s.jwt_secret, algorithms=[_JWT_ALG], audience=s.jwt_audience,
            issuer=s.jwt_issuer, options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
        if payload.get("type") != "access":
            return None
        return uuid.UUID(payload["sub"])
    except (jwt.PyJWTError, ValueError, KeyError):
        return None


# ------------------------------------------------------------------ opaque API tokens
API_TOKEN_PREFIX = "tg_"  # never a valid JWT (JWTs start with "eyJ")


@dataclass(frozen=True)
class NewApiToken:
    token: str       # shown to the user once, never stored
    token_hash: str  # stored
    prefix: str      # stored, for display


def new_api_token(kind: str) -> NewApiToken:
    token = f"{API_TOKEN_PREFIX}{kind}_{secrets.token_urlsafe(32)}"  # 256 bits of entropy
    return NewApiToken(token=token, token_hash=hash_api_token(token), prefix=token[: len(kind) + 9])


def hash_api_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def looks_like_api_token(token: str) -> bool:
    return token.startswith(API_TOKEN_PREFIX)


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())
