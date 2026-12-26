"""POST /api/eval/token — exact competition contract."""

from __future__ import annotations

import pytest
from sqlalchemy import select

from app.core.security import hash_api_token
from app.db.models import Address, ApiToken, User
from tests.api.helpers import auth, eval_token

pytestmark = pytest.mark.db

CONTRACT_EXAMPLE = {"diet": "veg", "allergens": ["peanuts"], "city": "Mumbai", "budget": 500}


async def test_contract_example_exact_response(client):
    r = await client.post("/api/eval/token", json=CONTRACT_EXAMPLE)
    assert r.status_code == 201  # fresh user created
    assert r.headers["content-type"].startswith("application/json")
    body = r.json()
    assert list(body.keys()) == ["token"]
    assert isinstance(body["token"], str) and len(body["token"]) >= 40


async def test_no_login_required_and_token_works_as_bearer(client):
    token = await eval_token(client)
    r = await client.get("/api/profile", headers=auth(token))
    assert r.status_code == 200
    p = r.json()
    assert (p["diet"], p["allergens"], p["city"], p["default_budget"], p["is_eval_user"]) == (
        "veg", ["peanut"], "Mumbai", 500, True
    )


async def test_every_call_creates_a_fresh_user(client):
    t1, t2 = await eval_token(client), await eval_token(client)
    assert t1 != t2
    u1 = (await client.get("/api/profile", headers=auth(t1))).json()["id"]
    u2 = (await client.get("/api/profile", headers=auth(t2))).json()["id"]
    assert u1 != u2


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian", "nonveg"])
async def test_all_contract_diets(client, diet):
    token = await eval_token(client, diet=diet, allergens=[], city="Pune")
    assert (await client.get("/api/profile", headers=auth(token))).json()["diet"] == diet


async def test_optional_fields_and_city_alias(client):
    r = await client.post("/api/eval/token", json={"diet": "nonveg", "city": "bangalore"})
    assert r.status_code == 201
    p = (await client.get("/api/profile", headers=auth(r.json()["token"]))).json()
    assert (p["allergens"], p["city"], p["default_budget"]) == ([], "Bengaluru", None)


async def test_unknown_allergens_accepted_and_stored_normalised(client):
    token = await eval_token(client, allergens=["Peanuts", "SESAME", " sesame ", "Fish", "Tree Nuts", "mustard seeds"])
    p = (await client.get("/api/profile", headers=auth(token))).json()
    assert p["allergens"] == ["peanut", "tree_nut", "fish", "mustard_seeds", "sesame"]


async def test_eval_user_gets_default_address_in_city(client):
    token = await eval_token(client, city="Chennai")
    addrs = (await client.get("/api/addresses", headers=auth(token))).json()
    assert len(addrs) == 1 and addrs[0]["is_default"] and addrs[0]["city"] == "Chennai"
    assert 12.9 < addrs[0]["lat"] < 13.2 and 80.1 < addrs[0]["lng"] < 80.4


@pytest.mark.parametrize(
    "body,field",
    [
        ({"city": "Mumbai"}, "diet"),
        ({"diet": "veg"}, "city"),
        ({"diet": "vegan", "city": "Mumbai"}, "diet"),
        ({"diet": "veg", "city": "Mumbai", "allergens": [""]}, "allergens"),
        ({"diet": "veg", "city": "Mumbai", "allergens": [7]}, "allergens"),
        ({"diet": "veg", "city": "Mumbai", "allergens": ["x" * 41]}, "allergens"),
        ({"diet": "veg", "city": "Mumbai", "allergens": {"a": 1}}, "allergens"),
        ({"diet": "veg", "city": "Mumbai", "budget": -1}, "budget"),
        ({"diet": "veg", "city": "Atlantis"}, "city"),
    ],
)
async def test_invalid_requests_are_422_with_field(client, body, field):
    r = await client.post("/api/eval/token", json=body)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert any(field in d["loc"] for d in err["details"]), err


async def test_malformed_json_is_422(client):
    r = await client.post("/api/eval/token", content=b"{not json", headers={"content-type": "application/json"})
    assert r.status_code == 422


async def test_extra_fields_are_ignored(client):
    r = await client.post("/api/eval/token", json={**CONTRACT_EXAMPLE, "name": "x", "is_admin": True})
    assert r.status_code == 201


async def test_eval_users_are_isolated(client):
    t1, t2 = await eval_token(client), await eval_token(client)
    a1 = (await client.get("/api/addresses", headers=auth(t1))).json()[0]["id"]
    for method, path in [("GET", f"/api/addresses/{a1}"), ("PATCH", f"/api/addresses/{a1}"),
                         ("DELETE", f"/api/addresses/{a1}"), ("POST", f"/api/addresses/{a1}/default")]:
        r = await client.request(method, path, headers=auth(t2), json={} if method == "PATCH" else None)
        assert r.status_code == 404, (method, path, r.text)
    assert (await client.get(f"/api/addresses/{a1}", headers=auth(t1))).status_code == 200


async def test_token_stored_only_as_hash_and_cannot_password_login(client, db_session_maker):
    token = await eval_token(client)
    async with db_session_maker() as s:
        row = (await s.execute(select(ApiToken).where(ApiToken.token_hash == hash_api_token(token)))).scalar_one()
        assert row.kind.value == "eval" and row.expires_at is not None
        assert token not in (row.token_prefix + row.token_hash) or len(row.token_prefix) < len(token)
        user = await s.get(User, row.user_id)
        assert user.is_eval_user and user.password_hash is None
        n_addr = len((await s.execute(select(Address).where(Address.user_id == user.id))).all())
        assert n_addr == 1
    r = await client.post("/api/auth/login", json={"email": user.email, "password": "anything1"})
    assert r.status_code == 401


async def test_rate_limited(client, monkeypatch):
    from app.api.routers import eval as ev
    from app.core.ratelimit import RateLimiter

    monkeypatch.setattr(ev, "_limiter", RateLimiter(2, 60))
    codes = [(await client.post("/api/eval/token", json=CONTRACT_EXAMPLE)).status_code for _ in range(3)]
    assert codes == [201, 201, 429]
