from __future__ import annotations

import uuid

import pytest

from tests.api.helpers import auth, register

pytestmark = pytest.mark.db


# ---------------------------------------------------------------- profile
async def test_profile_patch_semantics(client):
    token, _ = await register(client, diet="veg", default_budget=300)
    h = auth(token)
    r = await client.patch("/api/profile", headers=h, json={"allergens": ["peanuts", "Dairy"]})
    assert r.status_code == 200
    p = r.json()
    assert p["allergens"] == ["dairy", "peanut"] and p["diet"] == "veg" and p["default_budget"] == 300

    p = (await client.patch("/api/profile", headers=h, json={
        "diet": "eggetarian", "city": "hyderabad", "name": "  Ravi "})).json()
    assert (p["diet"], p["city"], p["name"]) == ("eggetarian", "Hyderabad", "Ravi")

    p = (await client.patch("/api/profile", headers=h, json={"default_budget": None})).json()
    assert p["default_budget"] is None
    p = (await client.patch("/api/profile", headers=h, json={"allergens": []})).json()
    assert p["allergens"] == []
    assert (await client.get("/api/profile", headers=h)).json() == p


async def test_profile_accepts_unknown_allergens(client):
    token, _ = await register(client)
    r = await client.patch("/api/profile", headers=auth(token), json={"allergens": ["Kiwi", "KIWI", "milk"]})
    assert r.status_code == 200 and r.json()["allergens"] == ["dairy", "kiwi"]


@pytest.mark.parametrize(
    "body",
    [{"diet": "vegan"}, {"diet": None}, {"allergens": [""]}, {"allergens": None},
     {"city": "Kolkata"}, {"city": None}, {"default_budget": 0}, {"email": "x@example.com"},
     {"is_eval_user": True}],
)
async def test_profile_patch_validation(client, body):
    token, _ = await register(client)
    r = await client.patch("/api/profile", headers=auth(token), json=body)
    assert r.status_code == 422, (body, r.text)


# ---------------------------------------------------------------- addresses
async def test_address_lifecycle_and_default_rules(client):
    token, _ = await register(client)
    h = auth(token)
    a = (await client.post("/api/addresses", headers=h, json={"line1": "1 MG Road", "city": "Bengaluru"})).json()
    assert a["is_default"] and a["label"] == "Home"
    assert 12.8 < a["lat"] < 13.1  # filled with the city centre

    b = await client.post("/api/addresses", headers=h, json={
        "label": "Work", "line1": "Tech Park", "city": "Bengaluru", "lat": 12.93, "lng": 77.69})
    assert b.status_code == 201 and not b.json()["is_default"]
    b = b.json()

    r = await client.post(f"/api/addresses/{b['id']}/default", headers=h)
    assert r.status_code == 200 and r.json()["is_default"]
    lst = (await client.get("/api/addresses", headers=h)).json()
    assert [x["id"] for x in lst if x["is_default"]] == [b["id"]] and lst[0]["id"] == b["id"]

    r = await client.patch(f"/api/addresses/{a['id']}", headers=h, json={"label": "Flat", "city": "Mumbai"})
    assert r.status_code == 200 and r.json()["city"] == "Mumbai" and 18.9 < r.json()["lat"] < 19.3

    # Deleting the default promotes the remaining address.
    assert (await client.delete(f"/api/addresses/{b['id']}", headers=h)).status_code == 204
    lst = (await client.get("/api/addresses", headers=h)).json()
    assert [x["id"] for x in lst] == [a["id"]] and lst[0]["is_default"]
    assert (await client.get(f"/api/addresses/{b['id']}", headers=h)).status_code == 404


async def test_new_default_address_unsets_old(client):
    token, _ = await register(client)
    h = auth(token)
    await client.post("/api/addresses", headers=h, json={"line1": "A", "city": "Delhi"})
    c = (await client.post("/api/addresses", headers=h, json={"line1": "B", "city": "Delhi", "is_default": True})).json()
    lst = (await client.get("/api/addresses", headers=h)).json()
    assert [x["id"] for x in lst if x["is_default"]] == [c["id"]]


@pytest.mark.parametrize(
    "body",
    [{"line1": "x", "city": "Atlantis"}, {"line1": "", "city": "Pune"}, {"city": "Pune"},
     {"line1": "x", "city": "Pune", "lat": 18.5}, {"line1": "x", "city": "Pune", "lat": 99, "lng": 73},
     {"line1": "x", "city": "Pune", "user_id": str(uuid.uuid4())}],
)
async def test_address_validation(client, body):
    token, _ = await register(client)
    assert (await client.post("/api/addresses", headers=auth(token), json=body)).status_code == 422


async def test_address_isolation_between_registered_users(client):
    alice, _ = await register(client)
    bob, _ = await register(client)
    a = (await client.post("/api/addresses", headers=auth(alice), json={"line1": "A", "city": "Pune"})).json()
    assert (await client.get("/api/addresses", headers=auth(bob))).json() == []
    for method, path in [("GET", f"/api/addresses/{a['id']}"), ("DELETE", f"/api/addresses/{a['id']}"),
                         ("POST", f"/api/addresses/{a['id']}/default")]:
        assert (await client.request(method, path, headers=auth(bob))).status_code == 404
    r = await client.patch(f"/api/addresses/{a['id']}", headers=auth(bob), json={"line1": "hacked"})
    assert r.status_code == 404
    assert (await client.get(f"/api/addresses/{a['id']}", headers=auth(alice))).json()["line1"] == "A"


# ---------------------------------------------------------------- personal API tokens
async def test_personal_token_lifecycle(client):
    jwt_token, user = await register(client)
    h = auth(jwt_token)
    r = await client.post("/api/tokens", headers=h, json={"name": "Claude Desktop"})
    assert r.status_code == 201
    created = r.json()
    raw = created["token"]
    assert raw.startswith("tg_mcp_") and created["kind"] == "mcp"

    me = await client.get("/api/profile", headers=auth(raw))
    assert me.status_code == 200 and me.json()["id"] == user["id"]

    listed = (await client.get("/api/tokens", headers=h)).json()
    assert len(listed) == 1 and "token" not in listed[0] and listed[0]["last_used_at"] is not None

    assert (await client.delete(f"/api/tokens/{created['id']}", headers=h)).status_code == 204
    assert (await client.get("/api/profile", headers=auth(raw))).status_code == 401
    assert (await client.delete(f"/api/tokens/{created['id']}", headers=h)).status_code == 204  # idempotent


async def test_cannot_revoke_someone_elses_token(client):
    alice, _ = await register(client)
    bob, _ = await register(client)
    t = (await client.post("/api/tokens", headers=auth(alice), json={})).json()
    assert (await client.delete(f"/api/tokens/{t['id']}", headers=auth(bob))).status_code == 404
    assert (await client.get("/api/profile", headers=auth(t["token"]))).status_code == 200


async def test_expired_token_rejected(client, db_session_maker):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import update

    from app.db.models import ApiToken

    jwt_token, _ = await register(client)
    t = (await client.post("/api/tokens", headers=auth(jwt_token), json={"expires_in_days": 1})).json()
    async with db_session_maker() as s:
        await s.execute(update(ApiToken).where(ApiToken.id == uuid.UUID(t["id"]))
                        .values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
        await s.commit()
    assert (await client.get("/api/profile", headers=auth(t["token"]))).status_code == 401


# ---------------------------------------------------------------- meta
async def test_cities_and_options(client):
    cities = (await client.get("/api/cities")).json()
    assert {c["city"] for c in cities} == {"Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"}
    assert all(c["restaurants"] == 20 for c in cities)
    opts = (await client.get("/api/meta/options")).json()
    assert opts["diets"] == ["veg", "eggetarian", "nonveg", "jain"]
    assert "peanut" in opts["allergens"] and len(opts["allergens"]) == 7
