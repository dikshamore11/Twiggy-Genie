"""The commerce tool layer shared by the MCP server and the Genie agent.

`run_tool` resolves the shopper from the authenticated user (never from tool
arguments), executes the service call, converts domain errors into a structured
`{"ok": false, "error": {...}}` result, and writes an audit row to tool_call_logs.
"""

from __future__ import annotations

import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError, ErrorCode
from app.db.models import ToolCallLog, User
from app.services.commerce import cart as cart_svc
from app.services.commerce import catalog, orders
from app.services.commerce.shopper import SessionConstraints, Shopper, load_shopper

log = logging.getLogger("twiggy.tools")

ToolFn = Callable[[AsyncSession, Shopper, dict[str, Any]], Awaitable[dict[str, Any]]]


def _int(v: Any, name: str, default: int | None = None) -> int | None:
    if v is None or v == "":
        return default
    if isinstance(v, bool):
        raise AppError(ErrorCode.VALIDATION_ERROR, f"'{name}' must be a number.", 422)
    try:
        f = float(v)
    except (TypeError, ValueError):
        raise AppError(ErrorCode.VALIDATION_ERROR, f"'{name}' must be a number.", 422) from None
    if f != int(f):
        raise AppError(ErrorCode.VALIDATION_ERROR, f"'{name}' must be a whole number.", 422)
    return int(f)


def _float(v: Any, name: str) -> float | None:
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        raise AppError(ErrorCode.VALIDATION_ERROR, f"'{name}' must be a number.", 422) from None


def _bool(v: Any, default: bool) -> bool:
    if v is None:
        return default
    if isinstance(v, str):
        return v.strip().lower() in ("1", "true", "yes", "y")
    return bool(v)


def _str(v: Any) -> str | None:
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def _required(args: dict, name: str) -> str:
    v = _str(args.get(name))
    if not v:
        raise AppError(ErrorCode.VALIDATION_ERROR, f"'{name}' is required.", 422)
    return v


async def _search(s, sh, a):
    return await catalog.search_restaurants(
        s, sh, city=_str(a.get("city")), query=_str(a.get("query")), cuisine=_str(a.get("cuisine")),
        max_price=_int(a.get("max_price"), "max_price"), min_spice=_int(a.get("min_spice"), "min_spice"),
        max_spice=_int(a.get("max_spice"), "max_spice"),
        max_eta_minutes=_int(a.get("max_eta_minutes"), "max_eta_minutes"),
        min_rating=_float(a.get("min_rating"), "min_rating"),
        open_only=_bool(a.get("open_only"), True), respect_profile=True,
        limit=_int(a.get("limit"), "limit", 10),
    )


async def _menu(s, sh, a):
    return await catalog.get_menu(s, sh, _required(a, "restaurant_id"))


async def _add(s, sh, a):
    return await cart_svc.add_to_cart(s, sh, _required(a, "dish_id"), _int(a.get("quantity"), "quantity", 1),
                                      _bool(a.get("replace_cart"), False))


async def _view(s, sh, a):
    return await cart_svc.view_cart(s, sh)


async def _update(s, sh, a):
    q = _int(a.get("quantity"), "quantity")
    if q is None:
        raise AppError(ErrorCode.VALIDATION_ERROR, "'quantity' is required.", 422)
    return await cart_svc.update_cart_item(s, sh, _required(a, "dish_id"), q)


async def _remove(s, sh, a):
    return await cart_svc.remove_from_cart(s, sh, _required(a, "dish_id"))


async def _clear(s, sh, a):
    return await cart_svc.clear_cart(s, sh)


async def _preview(s, sh, a):
    return await orders.preview_order(s, sh, _str(a.get("address_id")))


async def _place(s, sh, a):
    return await orders.place_order(s, sh, _required(a, "confirmation_id"), _bool(a.get("high_value_ack"), False))


async def _track(s, sh, a):
    return await orders.track_order(s, sh, _str(a.get("order_id")))


async def _cancel(s, sh, a):
    return await orders.cancel_order(s, sh, _required(a, "order_id"), _str(a.get("reason")))


async def _profile(s, sh, a):
    u = sh.user
    return {
        "name": u.name, "diet": sh.diet, "allergens": list(u.allergens or []),
        "session_allergens": list(sh.constraints.allergens), "city": sh.city,
        "default_budget": u.default_budget,
        "default_address": ({"id": str(sh.address.id), "label": sh.address.label, "line1": sh.address.line1,
                             "city": sh.address.city} if sh.address else None),
    }


TOOLS: dict[str, ToolFn] = {
    "search_restaurants": _search,
    "get_menu": _menu,
    "add_to_cart": _add,
    "view_cart": _view,
    "preview_order": _preview,
    "place_order": _place,
    "track_order": _track,
    "cancel_order": _cancel,
    # extras (approved): multi-turn edits and profile lookup
    "update_cart_item": _update,
    "remove_from_cart": _remove,
    "clear_cart": _clear,
    "get_profile": _profile,
}

REQUIRED_TOOLS = ("search_restaurants", "get_menu", "add_to_cart", "view_cart", "preview_order",
                  "place_order", "track_order", "cancel_order")


async def run_tool(
    session: AsyncSession,
    user: User,
    name: str,
    args: dict[str, Any] | None,
    *,
    source: str,
    chat_session_id: uuid.UUID | None = None,
    constraints: SessionConstraints | None = None,
) -> dict[str, Any]:
    args = dict(args or {})
    fn = TOOLS.get(name)
    started = time.perf_counter()
    # Identity comes from the authenticated user object only; re-load it so an
    # earlier rollback (which expires ORM state) can't break attribute access.
    user_id: uuid.UUID = sa_inspect(user).identity[0]
    user = await session.get(User, user_id, populate_existing=True)
    if user is None:
        return {"ok": False, "error": {"code": ErrorCode.UNAUTHORIZED, "message": "User no longer exists."}}
    if fn is None:
        result: dict[str, Any] = {"ok": False, "error": {"code": ErrorCode.NOT_FOUND, "message": f"Unknown tool '{name}'."}}
    else:
        try:
            shopper = await load_shopper(session, user, constraints)
            result = {"ok": True, **(await fn(session, shopper, args))}
        except AppError as e:
            await session.rollback()
            err: dict[str, Any] = {"code": e.code, "message": e.message}
            if e.details is not None:
                err["details"] = e.details
            result = {"ok": False, "error": err}
        except Exception:  # never leak internals to a client or the model
            log.exception("tool %s failed", name)
            await session.rollback()
            result = {"ok": False, "error": {"code": ErrorCode.INTERNAL, "message": "Internal error while running the tool."}}
    latency = int((time.perf_counter() - started) * 1000)
    try:
        session.add(ToolCallLog(
            user_id=user_id, session_id=chat_session_id, source=source, tool=name[:64],
            args=_jsonable(args), ok=bool(result.get("ok")),
            error_code=(result.get("error") or {}).get("code"), latency_ms=latency,
        ))
        await session.commit()
    except Exception:
        log.exception("could not write tool log")
        await session.rollback()
    return result


def _jsonable(args: dict[str, Any]) -> dict[str, Any]:
    out = {}
    for k, v in list(args.items())[:20]:
        out[str(k)[:64]] = v if isinstance(v, (str, int, float, bool, type(None))) else str(v)[:200]
    return out
