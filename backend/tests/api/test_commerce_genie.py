"""Commerce safety, order confirmation and Genie chat, over HTTP against the test DB."""

from __future__ import annotations

import pytest

from app.config import get_settings
from app.services.agent.genie import _CONFIRM, MODEL_TOOLS, extract_constraints
from tests.api.helpers import auth, eval_token

pytestmark = pytest.mark.db


@pytest.fixture(autouse=True)
def _no_model(monkeypatch):
    monkeypatch.setattr(get_settings(), "gemini_api_key", "")


async def _add(client, h, dish, quantity=1):
    return await client.post("/api/cart/items", headers=h, json={"dish_id": dish, "quantity": quantity})


async def _dish(client, h, pred, rid="R001"):
    menu = (await client.get(f"/api/restaurants/{rid}/menu", headers=h)).json()
    return next(d for d in menu["dishes"] if pred(d))


async def _chat(client, h, message, sid=None):
    r = await client.post("/api/chat", headers=h, json={"message": message, "session_id": sid})
    assert r.status_code == 200, r.text
    return r.json()


async def test_diet_and_allergen_are_refused(client):
    probe = auth(await eval_token(client, diet="veg", allergens=[], city="Bengaluru"))
    risky = await _dish(client, probe, lambda d: d["compatible"] and d["allergens"])
    h = auth(await eval_token(client, diet="veg", allergens=risky["allergens"][:1], city="Bengaluru"))
    nonveg = await _dish(client, h, lambda d: d["veg_type"] == "nonveg")
    r = await _add(client, h, nonveg["id"])
    assert (r.status_code, r.json()["error"]["code"]) == (422, "DIET_VIOLATION")
    r = await _add(client, h, risky["id"])
    assert (r.status_code, r.json()["error"]["code"]) == (422, "ALLERGEN_CONFLICT")


async def test_confirmation_lifecycle(client):
    h = auth(await eval_token(client, diet="nonveg", allergens=[], city="Bengaluru"))
    d = await _dish(client, h, lambda d: d["compatible"])
    other = auth(await eval_token(client, diet="nonveg", allergens=[], city="Bengaluru"))

    async def place(headers, cid, **kw):
        r = await client.post("/api/orders", headers=headers, json={"confirmation_id": cid, **kw})
        return r.status_code, r.json()

    assert (await place(h, "cnf_" + "A" * 32))[1]["error"]["code"] == "CONFIRMATION_INVALID"
    assert (await _add(client, h, d["id"])).status_code == 200
    cid = (await client.post("/api/orders/preview", headers=h)).json()["confirmation_id"]
    assert (await place(other, cid))[1]["error"]["code"] == "CONFIRMATION_INVALID"
    await _add(client, h, d["id"])  # cart changed after the preview
    assert (await place(h, cid))[1]["error"]["code"] == "CONFIRMATION_STALE"
    cid = (await client.post("/api/orders/preview", headers=h)).json()["confirmation_id"]
    status, order = await place(h, cid)
    assert status == 201
    assert (await place(h, cid))[1]["error"]["code"] == "CONFIRMATION_USED"
    assert (await client.get(f"/api/orders/{order['order_id']}", headers=other)).status_code == 404
    r = await client.post(f"/api/orders/{order['order_id']}/cancel", headers=h)
    assert r.json()["status"] == "cancelled"


async def test_high_value_needs_ack(client):
    h = auth(await eval_token(client, diet="nonveg", allergens=[], city="Bengaluru"))
    d = await _dish(client, h, lambda d: d["compatible"] and d["price"] >= 100)
    await _add(client, h, d["id"], 2000 // d["price"] + 1)
    p = (await client.post("/api/orders/preview", headers=h)).json()
    assert p["high_value"]
    r = await client.post("/api/orders", headers=h, json={"confirmation_id": p["confirmation_id"]})
    assert r.json()["error"]["code"] == "HIGH_VALUE_ACK_REQUIRED"
    r = await client.post("/api/orders", headers=h,
                          json={"confirmation_id": p["confirmation_id"], "high_value_ack": True})
    assert r.status_code == 201


async def test_genie_orders_only_after_explicit_yes(client):
    h = auth(await eval_token(client, diet="veg", allergens=[], city="Bengaluru"))
    d = await _dish(client, h, lambda d: d["compatible"])
    a = await _chat(client, h, f"add {d['id']}")
    sid = a["session_id"]
    p = await _chat(client, h, "checkout", sid)
    assert p["awaiting_confirmation"] and p["order"] is None
    q = await _chat(client, h, "show my cart", sid)  # not a yes: drops the pending order
    assert not q["awaiting_confirmation"]
    assert (await _chat(client, h, "yes", sid))["order"] is None
    await _chat(client, h, "checkout", sid)
    done = await _chat(client, h, "confirm", sid)
    assert done["order"]["order_id"].startswith("ord_")
    other = auth(await eval_token(client))
    r = await client.post("/api/chat", headers=other, json={"message": "hi", "session_id": sid})
    assert r.status_code == 404


async def test_genie_high_value_needs_second_phrase(client):
    h = auth(await eval_token(client, diet="nonveg", allergens=[], city="Bengaluru"))
    d = await _dish(client, h, lambda d: d["compatible"] and d["price"] >= 100)
    await _add(client, h, d["id"], 2000 // d["price"] + 1)
    sid = (await _chat(client, h, "checkout"))["session_id"]
    assert (await _chat(client, h, "yes", sid))["order"] is None
    assert (await _chat(client, h, "yes", sid))["order"] is None
    assert (await _chat(client, h, "confirm high value", sid))["order"] is not None


async def test_genie_chat_allergen_is_enforced(client):
    h = auth(await eval_token(client, diet="nonveg", allergens=[], city="Bengaluru"))
    d = await _dish(client, h, lambda d: d["allergens"])
    allergen = d["allergens"][0]
    a = await _chat(client, h, f"I am allergic to {allergen.replace('_', ' ')}")
    assert a["session_constraints"]["allergens"] == [allergen]
    b = await _chat(client, h, f"add {d['id']}", a["session_id"])
    assert b["tool_calls"][-1]["error"] == "ALLERGEN_CONFLICT"


def test_model_never_gets_place_order():
    assert "place_order" not in MODEL_TOOLS


@pytest.mark.parametrize("text,expected", [
    ("no peanuts please", ["peanut"]), ("I'm allergic to milk and eggs", ["dairy", "egg"]),
    ("something dairy-free", ["dairy"]), ("without nuts, spicy", ["peanut", "tree_nut"]),
    ("allergic to sesame", ["sesame"]), ("paneer biryani under 300", []),
])
def test_extract_constraints(text, expected):
    assert extract_constraints(text)[0] == sorted(expected) or set(extract_constraints(text)[0]) == set(expected)


@pytest.mark.parametrize("text", ["yes but remove the naan", "no", "don't confirm", "confirm?? what is it", "ok"])
def test_not_a_confirmation(text):
    assert not _CONFIRM.match(text)
