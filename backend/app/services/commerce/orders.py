"""Order preview, placement, tracking and cancellation.

place_order runs as ONE transaction and only with a live confirmation ID
produced by preview_order for the same user, cart contents and address:

1. well-formed ID, row exists and belongs to the caller (else CONFIRMATION_INVALID)
2. not already used (CONFIRMATION_USED), not expired (CONFIRMATION_EXPIRED)
3. cart unchanged since the preview (CONFIRMATION_STALE)
4. restaurant still open; every item still safe for the user's diet/allergens
5. totals above the high-value threshold need high_value_ack=true (HIGH_VALUE_ACK_REQUIRED)

The confirmation is then marked used and the order created; the database
enforces single use again (UNIQUE orders.confirmation_id, CHECK used_at <= expires_at).
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.core.errors import AppError, ErrorCode, NotFound
from app.db.enums import OrderStatus
from app.db.models import Address, Order, OrderConfirmation, OrderItem, OrderStatusEvent, Restaurant
from app.services import address_service
from app.services.commerce import cart as cart_svc
from app.services.commerce.geo import haversine_km, travel_minutes
from app.services.commerce.shopper import Shopper
from app.services.orders.confirmation import (
    CartLine, ConfirmationError, ConfirmationErrorCode, cart_fingerprint, is_well_formed,
    new_confirmation_id, new_order_id, validate_confirmation,
)
from app.services.safety.compat import check_dish, facts

_CANCELLABLE = {OrderStatus.placed, OrderStatus.accepted, OrderStatus.preparing}
_CONF_ERR_STATUS = {
    ConfirmationErrorCode.INVALID: (ErrorCode.CONFIRMATION_INVALID, 404),
    ConfirmationErrorCode.EXPIRED: (ErrorCode.CONFIRMATION_EXPIRED, 410),
    ConfirmationErrorCode.USED: (ErrorCode.CONFIRMATION_USED, 409),
    ConfirmationErrorCode.STALE: (ErrorCode.CONFIRMATION_STALE, 409),
}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _address_snapshot(a: Address) -> dict[str, Any]:
    return {"id": str(a.id), "label": a.label, "line1": a.line1, "city": a.city, "lat": a.lat, "lng": a.lng}


async def _resolve_address(session: AsyncSession, shopper: Shopper, address_id: str | None) -> Address:
    if address_id:
        try:
            aid = uuid.UUID(str(address_id))
        except ValueError:
            raise NotFound("Address") from None
        return await address_service.get_address(session, shopper.user_id, aid)  # owner-scoped
    if shopper.address is None:
        raise AppError(ErrorCode.NO_ADDRESS, "No delivery address on file. Add an address first.", 409)
    return shopper.address


def _safety_problems(pairs, shopper: Shopper) -> list[dict[str, Any]]:
    problems = []
    for _, d in pairs:
        c = check_dish(facts(d), shopper.diet, shopper.allergens)
        if not c.ok:
            problems.append({"dish_id": d.id, "name": d.name, "reasons": list(c.reasons)})
    return problems


def _lines(pairs) -> list[CartLine]:
    return [CartLine(d.id, ci.quantity, d.price) for ci, d in pairs]


async def preview_order(session: AsyncSession, shopper: Shopper, address_id: str | None = None) -> dict[str, Any]:
    s = get_settings()
    cart, pairs = await cart_svc.locked_cart_with_items(session, shopper)
    if not pairs:
        raise AppError(ErrorCode.CART_EMPTY, "Your cart is empty. Add dishes before previewing an order.", 409)
    restaurant = await session.get(Restaurant, cart.restaurant_id)
    cart_svc.assert_open(restaurant)
    problems = _safety_problems(pairs, shopper)
    if problems:
        raise AppError(ErrorCode.UNSAFE_CART, "Some cart items don't match your diet or allergens. Remove them first.",
                       422, details={"items": problems})
    address = await _resolve_address(session, shopper, address_id)

    subtotal = sum(d.price * ci.quantity for ci, d in pairs)
    fee = s.delivery_fee_rupees
    total = subtotal + fee
    dist = haversine_km(address.lat, address.lng, restaurant.lat, restaurant.lng)
    prep = max(d.prep_minutes for _, d in pairs)
    travel = travel_minutes(dist)
    eta = prep + travel
    high_value = total > s.high_value_threshold_rupees
    items = [{"dish_id": d.id, "name": d.name, "quantity": ci.quantity, "unit_price": d.price,
              "line_total": d.price * ci.quantity, "veg_type": getattr(d.veg_type, "value", d.veg_type),
              "allergens": list(d.allergens)} for ci, d in pairs]
    now = _now()
    conf = OrderConfirmation(
        id=new_confirmation_id(),
        user_id=shopper.user_id,
        restaurant_id=restaurant.id,
        address_id=address.id,
        cart_version=cart.version,
        cart_hash=cart_fingerprint(restaurant.id, _lines(pairs), address.id),
        items=items,
        address_snapshot={**_address_snapshot(address), "distance_km": round(dist, 2),
                          "travel_minutes": travel, "prep_minutes": prep},
        subtotal=subtotal, delivery_fee=fee, total=total, eta_minutes=eta,
        high_value=high_value,
        created_at=now,
        expires_at=now + timedelta(seconds=s.confirmation_ttl_seconds),
    )
    session.add(conf)
    await session.commit()

    warnings = []
    if shopper.max_total is not None and total > shopper.max_total:
        warnings.append({"code": ErrorCode.SPENDING_CAP_EXCEEDED,
                         "message": f"Total ₹{total} is above your stated limit of ₹{shopper.max_total}."})
    if shopper.budget is not None and total > shopper.budget:
        warnings.append({"code": "OVER_BUDGET",
                         "message": f"Total ₹{total} is above your default budget of ₹{shopper.budget}."})
    msg = (f"Order preview: ₹{total} from {restaurant.name}, about {eta} min. "
           "Ask the user to confirm before calling place_order with this confirmation_id.")
    if high_value:
        msg += (f" The total is above ₹{s.high_value_threshold_rupees}: the user must explicitly confirm the "
                "high amount again, then call place_order with high_value_ack=true.")
    return {
        "confirmation_id": conf.id,
        "expires_at": conf.expires_at.isoformat(),
        "expires_in_seconds": s.confirmation_ttl_seconds,
        "restaurant": {"id": restaurant.id, "name": restaurant.name, "city": restaurant.city},
        "items": items,
        "subtotal": subtotal,
        "delivery_fee": fee,
        "total": total,
        "eta_minutes": eta,
        "distance_km": round(dist, 2),
        "address": _address_snapshot(address),
        "high_value": high_value,
        "requires_high_value_ack": high_value,
        "high_value_threshold": s.high_value_threshold_rupees,
        "warnings": warnings,
        "message": msg,
    }


def _conf_error(e: ConfirmationError, details: dict | None = None) -> AppError:
    code, status = _CONF_ERR_STATUS[e.code]
    return AppError(code, e.message, status, details=details)


async def place_order(
    session: AsyncSession, shopper: Shopper, confirmation_id: str, high_value_ack: bool = False
) -> dict[str, Any]:
    if not is_well_formed(confirmation_id):
        raise _conf_error(ConfirmationError(ConfirmationErrorCode.INVALID, "Confirmation ID is not valid."))
    now = _now()
    conf = (await session.execute(
        select(OrderConfirmation)
        .where(OrderConfirmation.id == confirmation_id, OrderConfirmation.user_id == shopper.user_id)
        .with_for_update()
    )).scalar_one_or_none()
    if conf is not None and conf.used_at is not None:
        existing = (await session.execute(
            select(Order.id).where(Order.confirmation_id == conf.id, Order.user_id == shopper.user_id)
        )).scalar_one_or_none()
        await session.rollback()
        raise _conf_error(ConfirmationError(ConfirmationErrorCode.USED, "This confirmation ID was already used."),
                          {"order_id": existing} if existing else None)
    cart, pairs = await cart_svc.locked_cart_with_items(session, shopper)
    current_hash = cart_fingerprint(cart.restaurant_id or "", _lines(pairs), conf.address_id) if conf else ""
    try:
        validate_confirmation(conf, user_id=shopper.user_id, now=now,
                              current_cart_version=cart.version, current_cart_hash=current_hash)
    except ConfirmationError as e:
        await session.rollback()
        raise _conf_error(e) from None

    restaurant = await session.get(Restaurant, conf.restaurant_id)
    try:
        cart_svc.assert_open(restaurant)
        problems = _safety_problems(pairs, shopper)
        if problems:
            raise AppError(ErrorCode.UNSAFE_CART, "Cart items no longer match your diet or allergens.", 422,
                           details={"items": problems})
        # the address must still exist and still belong to the caller
        await address_service.get_address(session, shopper.user_id, conf.address_id)
        if conf.high_value and not high_value_ack:
            raise AppError(
                ErrorCode.HIGH_VALUE_ACK_REQUIRED,
                f"This order is ₹{conf.total}, above ₹{get_settings().high_value_threshold_rupees}. "
                "Ask the user to explicitly confirm the amount again, then call place_order with high_value_ack=true.",
                409, details={"total": conf.total, "confirmation_id": conf.id},
            )
    except AppError:
        await session.rollback()
        raise

    order = Order(
        id=new_order_id(),
        user_id=shopper.user_id,
        restaurant_id=conf.restaurant_id,
        confirmation_id=conf.id,
        address_snapshot=conf.address_snapshot,
        status=OrderStatus.placed,
        subtotal=conf.subtotal, delivery_fee=conf.delivery_fee, total=conf.total,
        eta_minutes=conf.eta_minutes,
        placed_at=now,
        estimated_delivery_at=now + timedelta(minutes=conf.eta_minutes),
    )
    for ci, d in pairs:
        order.items.append(OrderItem(dish_id=d.id, name=d.name, unit_price=d.price, quantity=ci.quantity,
                                     veg_type=d.veg_type, allergens=list(d.allergens)))
    conf.used_at = now
    if conf.high_value:
        conf.high_value_ack_at = now
    session.add(order)
    session.add(OrderStatusEvent(order_id=order.id, status=OrderStatus.placed, at=now))
    await cart_svc.empty_cart_in_tx(session, cart)
    await session.commit()
    return {
        "order_id": order.id,
        "status": order.status.value,
        "restaurant": {"id": restaurant.id, "name": restaurant.name},
        "items": conf.items,
        "subtotal": order.subtotal,
        "delivery_fee": order.delivery_fee,
        "total": order.total,
        "eta_minutes": order.eta_minutes,
        "placed_at": order.placed_at.isoformat(),
        "estimated_delivery_at": order.estimated_delivery_at.isoformat(),
        "address": {k: v for k, v in conf.address_snapshot.items() if k in ("id", "label", "line1", "city")},
        "message": f"Order {order.id} placed. Arriving in about {order.eta_minutes} minutes.",
    }


def _schedule(order: Order) -> list[tuple[OrderStatus, datetime]]:
    """Simulated kitchen/rider timeline derived from prep and travel time."""
    snap = order.address_snapshot or {}
    prep = int(snap.get("prep_minutes") or max(1, order.eta_minutes // 2))
    t0 = order.placed_at
    accepted = t0 + timedelta(minutes=1)
    preparing = t0 + timedelta(minutes=2)
    out = t0 + timedelta(minutes=max(3, prep))
    delivered = max(out + timedelta(minutes=1), order.estimated_delivery_at)
    return [(OrderStatus.placed, t0), (OrderStatus.accepted, accepted), (OrderStatus.preparing, preparing),
            (OrderStatus.out_for_delivery, out), (OrderStatus.delivered, delivered)]


async def _advance(session: AsyncSession, order: Order, now: datetime) -> None:
    if order.status == OrderStatus.cancelled:
        return
    seen = {e.status for e in (await session.execute(
        select(OrderStatusEvent).where(OrderStatusEvent.order_id == order.id))).scalars()}
    for status, at in _schedule(order):
        if at <= now and status not in seen:
            session.add(OrderStatusEvent(order_id=order.id, status=status, at=at))
            order.status = status
        elif at <= now:
            order.status = status


async def _get_order(session: AsyncSession, shopper: Shopper, order_id: str | None, *, lock: bool = False) -> Order:
    stmt = select(Order).where(Order.user_id == shopper.user_id).options(selectinload(Order.items))
    if order_id:
        stmt = stmt.where(Order.id == str(order_id).strip())
    else:
        stmt = stmt.order_by(Order.placed_at.desc()).limit(1)
    if lock:
        stmt = stmt.with_for_update(of=Order)
    order = (await session.execute(stmt)).scalar_one_or_none()
    if order is None:
        raise NotFound("Order")
    return order


async def _order_out(session: AsyncSession, order: Order, now: datetime) -> dict[str, Any]:
    events = list((await session.execute(
        select(OrderStatusEvent).where(OrderStatusEvent.order_id == order.id).order_by(OrderStatusEvent.at, OrderStatusEvent.id)
    )).scalars())
    restaurant = await session.get(Restaurant, order.restaurant_id)
    remaining = None
    if order.status not in (OrderStatus.cancelled, OrderStatus.delivered):
        remaining = max(0, int((order.estimated_delivery_at - now).total_seconds() // 60))
    return {
        "order_id": order.id,
        "status": order.status.value,
        "restaurant": {"id": restaurant.id, "name": restaurant.name} if restaurant else None,
        "items": [{"dish_id": i.dish_id, "name": i.name, "quantity": i.quantity, "unit_price": i.unit_price}
                  for i in order.items],
        "total": order.total,
        "placed_at": order.placed_at.isoformat(),
        "estimated_delivery_at": order.estimated_delivery_at.isoformat(),
        "eta_remaining_minutes": remaining,
        "timeline": [{"status": e.status.value, "at": e.at.isoformat()} for e in events],
        "cancelled_at": order.cancelled_at.isoformat() if order.cancelled_at else None,
        "cancel_reason": order.cancel_reason,
        "cancellable": order.status in _CANCELLABLE,
    }


async def track_order(session: AsyncSession, shopper: Shopper, order_id: str | None = None) -> dict[str, Any]:
    now = _now()
    order = await _get_order(session, shopper, order_id, lock=True)
    await _advance(session, order, now)
    await session.flush()
    out = await _order_out(session, order, now)
    await session.commit()
    return out


async def cancel_order(session: AsyncSession, shopper: Shopper, order_id: str, reason: str | None = None) -> dict[str, Any]:
    if not order_id:
        raise NotFound("Order")
    now = _now()
    order = await _get_order(session, shopper, order_id, lock=True)
    await _advance(session, order, now)
    if order.status not in _CANCELLABLE:
        status = order.status.value
        await session.commit()
        raise AppError(ErrorCode.CANCEL_NOT_ALLOWED,
                       f"Order {order.id} is {status.replace('_', ' ')} and can no longer be cancelled.",
                       409, details={"order_id": order.id, "status": status})
    order.status = OrderStatus.cancelled
    order.cancelled_at = now
    order.cancel_reason = (reason or "Cancelled by user")[:500]
    session.add(OrderStatusEvent(order_id=order.id, status=OrderStatus.cancelled, at=now))
    await session.flush()
    out = await _order_out(session, order, now)
    await session.commit()
    out["message"] = f"Order {order.id} cancelled."
    return out


async def list_orders(session: AsyncSession, shopper: Shopper, limit: int = 20) -> list[dict[str, Any]]:
    now = _now()
    orders = list((await session.execute(
        select(Order).where(Order.user_id == shopper.user_id).options(selectinload(Order.items))
        .order_by(Order.placed_at.desc()).limit(max(1, min(limit, 50)))
    )).scalars())
    out = []
    for o in orders:
        await _advance(session, o, now)
        await session.flush()
        out.append(await _order_out(session, o, now))
    await session.commit()
    return out
