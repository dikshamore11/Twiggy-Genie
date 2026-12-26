from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import jwt

from app.config import get_settings
from app.core.ratelimit import RateLimiter
from app.core.security import (
    create_access_token, decode_access_token, hash_api_token, hash_password, looks_like_api_token,
    new_api_token, verify_password,
)


def test_password_hash_is_argon2id_and_salted():
    h1, h2 = hash_password("pa55word"), hash_password("pa55word")
    assert h1.startswith("$argon2id$") and h1 != h2
    assert verify_password("pa55word", h1)
    assert not verify_password("wrong", h1)
    assert not verify_password("pa55word", None)        # unknown user
    assert not verify_password("pa55word", "garbage")    # corrupt hash


def test_jwt_roundtrip():
    uid = uuid.uuid4()
    tok = create_access_token(uid)
    assert decode_access_token(tok.token) == uid
    assert tok.expires_in == get_settings().jwt_access_ttl_minutes * 60


def test_jwt_expired_rejected():
    uid = uuid.uuid4()
    old = datetime.now(timezone.utc) - timedelta(days=2)
    assert decode_access_token(create_access_token(uid, now=old).token) is None


def _forge(**overrides) -> str:
    s = get_settings()
    now = int(datetime.now(timezone.utc).timestamp())
    payload = {"sub": str(uuid.uuid4()), "type": "access", "iss": s.jwt_issuer, "aud": s.jwt_audience,
               "iat": now, "exp": now + 600}
    payload.update(overrides)
    key = overrides.pop("_key", s.jwt_secret) if "_key" in overrides else s.jwt_secret
    payload.pop("_key", None)
    return jwt.encode(payload, key, algorithm="HS256")


def test_jwt_rejections():
    s = get_settings()
    assert decode_access_token(_forge(_key="x" * 40)) is None           # wrong secret
    assert decode_access_token(_forge(aud="other")) is None              # wrong audience
    assert decode_access_token(_forge(iss="other")) is None              # wrong issuer
    assert decode_access_token(_forge(type="refresh")) is None           # wrong type
    assert decode_access_token(_forge(sub="not-a-uuid")) is None
    none_alg = jwt.encode({"sub": str(uuid.uuid4()), "aud": s.jwt_audience, "iss": s.jwt_issuer,
                           "type": "access", "iat": 1, "exp": 9999999999}, None, algorithm="none")
    assert decode_access_token(none_alg) is None                         # alg=none
    good = create_access_token(uuid.uuid4()).token
    assert decode_access_token(good[:-2] + ("AA" if not good.endswith("AA") else "BB")) is None


def test_api_tokens():
    a, b = new_api_token("eval"), new_api_token("eval")
    assert a.token != b.token and a.token.startswith("tg_eval_")
    assert looks_like_api_token(a.token) and not looks_like_api_token("eyJhbGciOi")
    assert a.token_hash == hash_api_token(a.token) and len(a.token_hash) == 64
    assert a.token not in a.token_hash and a.prefix == a.token[: len(a.prefix)]
    assert len(a.token) >= 50


def test_rate_limiter():
    rl = RateLimiter(3, 60)
    assert [rl.allow("ip", now=t) for t in (0, 1, 2, 3)] == [True, True, True, False]
    assert rl.allow("other", now=3)
    assert rl.allow("ip", now=61)  # window slid
