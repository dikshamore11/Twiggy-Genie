"""End-to-end check of the remote MCP server with the official MCP Python client.

Usage:  python -m scripts.mcp_smoke http://127.0.0.1:8000
Creates a fresh eval user via POST /api/eval/token and drives all 8 required tools.
Exit code 0 only if every check passed.
"""

from __future__ import annotations

import asyncio
import json
import sys

import httpx

try:
    import httpx2 as mcp_httpx  # the MCP 2.x client uses httpx2
except ImportError:  # pragma: no cover
    mcp_httpx = httpx

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

RESULTS: list[tuple[str, bool]] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    RESULTS.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name}{('  ' + extra) if extra else ''}")


async def call(s: ClientSession, name: str, args: dict | None = None) -> dict:
    r = await s.call_tool(name, args or {})
    data = getattr(r, "structured_content", None) or getattr(r, "structuredContent", None)
    if data is None:
        data = json.loads(r.content[0].text)
    return data


async def main(base: str) -> int:
    with httpx.Client(base_url=base, timeout=30) as c:
        token = c.post("/api/eval/token", json={"diet": "veg", "allergens": ["peanuts"], "city": "Bengaluru",
                                                "budget": 500}).json()["token"]
        r = c.post(f"{base}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                   headers={"Accept": "application/json, text/event-stream"})
        check("no bearer token -> 401", r.status_code == 401, f"WWW-Authenticate: {r.headers.get('www-authenticate')}")
        r = c.post(f"{base}/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                   headers={"Accept": "application/json, text/event-stream", "Authorization": "Bearer tg_eval_bogus"})
        check("invalid bearer token -> 401", r.status_code == 401)

    http = mcp_httpx.AsyncClient(headers={"Authorization": f"Bearer {token}"}, timeout=60)
    async with streamable_http_client(f"{base}/mcp", http_client=http) as streams:
        read, write = streams[0], streams[1]
        async with ClientSession(read, write) as s:
            await s.initialize()
            tools = sorted(t.name for t in (await s.list_tools()).tools)
            required = ["add_to_cart", "cancel_order", "get_menu", "place_order", "preview_order",
                        "search_restaurants", "track_order", "view_cart"]
            check("all 8 required tools listed", all(t in tools for t in required), str(tools))

            res = await call(s, "search_restaurants", {"query": "dosa", "max_price": 400})
            names = [x["name"] for x in res.get("restaurants", [])]
            check("search_restaurants ok", res["ok"] and len(names) > 0, f"{len(names)} results: {names[:3]}")
            unsafe = [d for x in res["restaurants"] for d in x["matching_dishes"] if not d["compatible"]]
            check("search shows only diet/allergen-safe dishes", not unsafe)

            menu = await call(s, "get_menu", {"restaurant_id": "R001"})
            check("get_menu R001 returns 25 dishes", menu["ok"] and len(menu["dishes"]) == 25,
                  f"{menu['restaurant']['name']}, compatible={menu['compatible_count']}")

            nonveg = next(d for d in menu["dishes"] if d["veg_type"] == "nonveg")
            r = await call(s, "add_to_cart", {"dish_id": nonveg["id"]})
            check("veg user: nonveg dish refused", not r["ok"] and r["error"]["code"] == "DIET_VIOLATION",
                  f"{nonveg['id']} {nonveg['name']}: {r.get('error', {}).get('code')}")

            r = await call(s, "add_to_cart", {"dish_id": "D0001", "quantity": 1})
            check("add_to_cart D0001 (veg, no peanut)", r["ok"], f"total={r.get('cart', {}).get('total')}")
            cart = await call(s, "view_cart")
            check("view_cart shows the item", cart["ok"] and cart["items"][0]["dish_id"] == "D0001",
                  f"total={cart['total']} eta={cart['eta_minutes']}")

            r = await call(s, "place_order", {"confirmation_id": "cnf_" + "A" * 32})
            check("place_order with a made-up confirmation id refused",
                  not r["ok"] and r["error"]["code"] == "CONFIRMATION_INVALID")

            pv = await call(s, "preview_order")
            check("preview_order returns confirmation_id", pv["ok"] and pv["confirmation_id"].startswith("cnf_"),
                  f"total={pv.get('total')} eta={pv.get('eta_minutes')}")
            po = await call(s, "place_order", {"confirmation_id": pv["confirmation_id"]})
            check("place_order with valid confirmation", po["ok"] and po["order_id"].startswith("ord_"),
                  f"{po.get('order_id')} status={po.get('status')}")
            again = await call(s, "place_order", {"confirmation_id": pv["confirmation_id"]})
            check("confirmation id cannot be reused", not again["ok"] and again["error"]["code"] == "CONFIRMATION_USED")

            tr = await call(s, "track_order", {"order_id": po["order_id"]})
            check("track_order", tr["ok"] and tr["status"] in ("placed", "accepted"), f"status={tr.get('status')}")
            cn = await call(s, "cancel_order", {"order_id": po["order_id"], "reason": "smoke test"})
            check("cancel_order", cn["ok"] and cn["status"] == "cancelled")

            closed = await call(s, "get_menu", {"restaurant_id": "R013"})
            veg_closed = next(d for d in closed["dishes"] if d["compatible"])
            r = await call(s, "add_to_cart", {"dish_id": veg_closed["id"]})
            check("closed restaurant R013 refuses orders", not r["ok"] and r["error"]["code"] == "RESTAURANT_CLOSED")
    await http.aclose()

    failed = [n for n, ok in RESULTS if not ok]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} MCP checks passed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1].rstrip("/") if len(sys.argv) > 1 else "http://127.0.0.1:8000")))
