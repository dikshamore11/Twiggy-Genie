"""The MCP server, driven with JSON-RPC over its real ASGI app and auth layer."""

from __future__ import annotations

import httpx
import pytest

from tests.api.helpers import eval_token

pytestmark = pytest.mark.db
REQUIRED = {"search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
            "place_order", "track_order", "cancel_order"}


async def test_mcp_auth_tools_and_order_flow(client, db_session_maker, monkeypatch):
    from app.main import create_app
    from app.mcp_server import server

    monkeypatch.setattr(server, "get_sessionmaker", lambda: db_session_maker)
    token = await eval_token(client, diet="veg", allergens=["peanuts"], city="Bengaluru")
    app = create_app()
    async with app.state.mcp.session_manager.run(), httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test",
        headers={"Accept": "application/json, text/event-stream"},
    ) as c:
        async def rpc(method, params=None, tok=token):
            return await c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                                headers={"Authorization": f"Bearer {tok}"} if tok else {})

        async def call(name, **args):
            r = await rpc("tools/call", {"name": name, "arguments": args})
            assert r.status_code == 200, r.text
            return r.json()["result"]["structuredContent"]

        assert (await rpc("tools/list", tok=None)).status_code == 401
        assert (await rpc("tools/list", tok="tg_eval_bogus")).status_code == 401
        r = await rpc("tools/list")
        assert r.headers["content-length"] == str(len(r.content))
        assert REQUIRED <= {t["name"] for t in r.json()["result"]["tools"]}

        assert (await call("search_restaurants", query="dosa"))["ok"]
        menu = await call("get_menu", restaurant_id="R001")
        bad = next(d for d in menu["dishes"] if d["veg_type"] == "nonveg")
        good = next(d for d in menu["dishes"] if d["compatible"])
        assert (await call("add_to_cart", dish_id=bad["id"]))["error"]["code"] == "DIET_VIOLATION"
        assert (await call("add_to_cart", dish_id=good["id"]))["ok"]
        assert (await call("view_cart"))["items"][0]["dish_id"] == good["id"]
        fake = await call("place_order", confirmation_id="cnf_" + "A" * 32)
        assert fake["error"]["code"] == "CONFIRMATION_INVALID"
        cid = (await call("preview_order"))["confirmation_id"]
        order = await call("place_order", confirmation_id=cid)
        assert order["ok"]
        assert (await call("place_order", confirmation_id=cid))["error"]["code"] == "CONFIRMATION_USED"
        assert (await call("track_order", order_id=order["order_id"]))["ok"]
        assert (await call("cancel_order", order_id=order["order_id"]))["status"] == "cancelled"
