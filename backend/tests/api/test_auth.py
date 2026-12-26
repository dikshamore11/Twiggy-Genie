from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest

from app.core.security import create_access_token
from tests.api.helpers import PASSWORD, auth, register

pytestmark = pytest.mark.db


async def test_register_login_me(client):
    email = f"Mixed-{uuid.uuid4().hex[:8]}@Example.com"
    r = await client.post("/api/auth/register", json={
        "email": email, "password": PASSWORD, "name": "Asha", "diet": "jain",
        "allergens": ["gluten", "nuts"], "city": "Pune", "default_budget": 400,
    })
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["token_type"] == "bearer" and body["expires_in"] > 0
    u = body["user"]
    assert u["email"] == email.lower()
    assert (u["diet"], u["allergens"], u["city"], u["default_budget"]) == (
        "jain", ["gluten", "peanut", "tree_nut"], "Pune", 400
    )
    assert "password" not in str(body) and "password_hash" not in body["user"]

    r = await client.post("/api/auth/login", json={"email": email.upper(), "password": PASSWORD})
    assert r.status_code == 200
    me = await client.get("/api/auth/me", headers=auth(r.json()["access_token"]))
    assert me.status_code == 200 and me.json()["id"] == u["id"]


async def test_register_defaults(client):
    _, u = await register(client)
    assert (u["diet"], u["allergens"], u["city"], u["default_budget"], u["is_eval_user"]) == (
        "nonveg", [], None, None, False
    )


async def test_duplicate_email_409(client):
    email = f"dup-{uuid.uuid4().hex[:8]}@example.com"
    assert (await client.post("/api/auth/register", json={"email": email, "password": PASSWORD})).status_code == 201
    r = await client.post("/api/auth/register", json={"email": email.upper(), "password": PASSWORD})
    assert r.status_code == 409 and r.json()["error"]["code"] == "EMAIL_TAKEN"


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "password": PASSWORD},
        {"email": "a@example.com", "password": "short1"},
        {"email": "a@example.com", "password": "onlyletters"},
        {"email": "a@example.com", "password": " padded123 "},
        {"email": "a@example.com", "password": "x1" * 70},
        {"email": "a@example.com", "password": PASSWORD, "diet": "vegan"},
        {"email": "a@example.com", "password": PASSWORD, "is_admin": True},
    ],
)
async def test_register_validation(client, body):
    r = await client.post("/api/auth/register", json=body)
    assert r.status_code == 422 and r.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_login_failures_are_indistinguishable(client):
    token, u = await register(client)
    wrong_pw = await client.post("/api/auth/login", json={"email": u["email"], "password": "Wrong-pass1"})
    no_user = await client.post("/api/auth/login", json={"email": "nobody@example.com", "password": "Wrong-pass1"})
    assert wrong_pw.status_code == no_user.status_code == 401
    assert wrong_pw.json() == no_user.json()


@pytest.mark.parametrize(
    "header",
    [None, "", "Bearer", "Bearer ", "Basic abc", "Bearer not-a-token", "Bearer tg_eval_doesnotexist",
     "Bearer eyJhbGciOiJIUzI1NiJ9.e30.x"],
)
async def test_protected_routes_need_valid_bearer(client, header):
    headers = {"Authorization": header} if header is not None else {}
    r = await client.get("/api/profile", headers=headers)
    assert r.status_code == 401
    assert r.headers.get("www-authenticate") == "Bearer"
    assert r.json()["error"]["code"] == "UNAUTHORIZED"


async def test_expired_jwt_rejected(client):
    _, u = await register(client)
    old = create_access_token(uuid.UUID(u["id"]), now=datetime.now(timezone.utc) - timedelta(days=1))
    assert (await client.get("/api/profile", headers=auth(old.token))).status_code == 401


async def test_jwt_for_deleted_user_rejected(client):
    ghost = create_access_token(uuid.uuid4()).token
    assert (await client.get("/api/profile", headers=auth(ghost))).status_code == 401


async def test_bearer_scheme_case_insensitive(client):
    token, _ = await register(client)
    assert (await client.get("/api/profile", headers={"Authorization": f"bearer {token}"})).status_code == 200
