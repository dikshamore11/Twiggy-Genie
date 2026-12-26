"""Per-user cart. One cart per user, one restaurant per cart.

Safety is enforced here, in code, for every item that enters the cart:
diet + allergens (`check_dish`), restaurant open, quantity bounds. The cart row
is locked (SELECT ... FOR UPDATE) for every mutation and its `version` is bumped,
which invalidates any earlier order preview.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import get_settings
from app.core.errors import AppError, ErrorCode, NotFound
from app.db.models import Cart, CartItem, Dish, Restaurant
from app.db.models.cart import MAX_LINE_QUANTITY
from app.services.commerce.catalog import get_dish, normalize_dish_id, restaurant_out
from app.services.commerce.geo import eta_minutes, haversine_km
from app.services.commerce.shopper import Shopper
from app.services.safety.compat import check_dish, facts


async def _get_cart(session: AsyncSession, shopper: Shopper, *, lock: bool) -> Cart:
    stmt = select(Cart).where(Cart.user_id == shopper.user_id)
    if lock:
        stmt = stmt.with_for_update()
    cart = (await session.execute(stmt)).scalar_one_or_none()
    if cart is None:
        cart = Cart(user_id=shopper.user_id, version=0)
        session.add(cart)
        await session.flush()
        if lock:
            cart = (await session.execute(stmt)).scalar_one()
    return cart


async def _items(session: AsyncSession, cart: Cart) -> list[tuple[CartItem, Dish]]:
    rows = await session.execute(
        select(CartItem, Dish)
        .join(Dish, Dish.id == CartItem.dish_id)
        .where(CartItem.cart_id == cart.id)
        .order_by(CartItem.added_at, CartItem.dish_id)
    )
    return [(ci, d) for ci, d in rows.all()]


def assert_dish_allowed(dish: Dish, shopper: Shopper) -> None:
    """Raise unless this dish is safe for the shopper. The only gate into the cart."""
    compat = check_dish(facts(dish), shopper.diet, shopper.allergens)
    if not compat.diet_ok:
        raise AppError(
            ErrorCode.DIET_VIOLATION,
            f"'{dish.name}' ({dish.id}) is not allowed for a {shopper.diet} diet.",
            422,
            details={"dish_id": dish.id, "reasons": list(compat.reasons)},
        )
    if compat.conflicting_allergens:
        raise AppError(
            ErrorCode.ALLERGEN_CONFLICT,
            f"'{dish.name}' ({dish.id}) conflicts with your allergens: "
            f"{', '.join(compat.conflicting_allergens)}.",
            422,
            details={"dish_id": dish.id, "allergens": list(compat.conflicting_allergens),
                     "reasons": list(compat.reasons)},
        )


def assert_open(r: Restaurant) -> None:
    if not r.is_open:
        raise AppError(
            ErrorCode.RESTAURANT_CLOSED,
            f"{r.name} ({r.id}) is closed and cannot take orders right now.",
            409,
            details={"restaurant_id": r.id},
        )


def _bump(cart: Cart) -> None:
    cart.version = (cart.version or 0) + 1


async def cart_view(session: AsyncSession, shopper: Shopper, cart: Cart | None = None) -> dict[str, Any]:
    s = get_settings()
    if cart is None:
        cart = await _get_cart(session, shopper, lock=False)
    pairs = await _items(session, cart)
    restaurant = await session.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    dist = None
    if restaurant is not None and shopper.lat is not None:
        dist = haversine_km(shopper.lat, shopper.lng, restaurant.lat, restaurant.lng)
    items: list[dict[str, Any]] = []
    warnings: list[dict[str, str]] = []
    subtotal = 0
    for ci, d in pairs:
        line = d.price * ci.quantity
        subtotal += line
        compat = check_dish(facts(d), shopper.diet, shopper.allergens)
        items.append({
            "dish_id": d.id, "name": d.name, "quantity": ci.quantity, "unit_price": d.price,
            "line_total": line, "veg_type": getattr(d.veg_type, "value", d.veg_type),
            "allergens": list(d.allergens), "prep_minutes": d.prep_minutes,
            "compatible": compat.ok,
        })
        if not compat.ok:
            warnings.append({"code": ErrorCode.UNSAFE_CART,
                             "message": f"{d.name} no longer matches your profile: {'; '.join(compat.reasons)}"})
    fee = s.delivery_fee_rupees if items else 0
    total = subtotal + fee
    eta = eta_minutes(max(d.prep_minutes for _, d in pairs), dist) if pairs and dist is not None else None
    if restaurant is not None and not restaurant.is_open:
        warnings.append({"code": ErrorCode.RESTAURANT_CLOSED, "message": f"{restaurant.name} is closed now."})
    if total > s.high_value_threshold_rupees:
        warnings.append({"code": "HIGH_VALUE",
                         "message": f"Total ₹{total} is above ₹{s.high_value_threshold_rupees}; "
                                    "placing it needs an extra confirmation."})
    if shopper.max_total is not None and total > shopper.max_total:
        warnings.append({"code": ErrorCode.SPENDING_CAP_EXCEEDED,
                         "message": f"Total ₹{total} is above your limit of ₹{shopper.max_total}."})
    elif shopper.budget is not None and total > shopper.budget:
        warnings.append({"code": "OVER_BUDGET",
                         "message": f"Total ₹{total} is above your default budget of ₹{shopper.budget}."})
    return {
        "restaurant": restaurant_out(restaurant, distance_km=dist) if restaurant else None,
        "items": items,
        "item_count": sum(i["quantity"] for i in items),
        "subtotal": subtotal,
        "delivery_fee": fee,
        "total": total,
        "eta_minutes": eta,
        "version": cart.version,
        "warnings": warnings,
    }


async def add_to_cart(
    session: AsyncSession, shopper: Shopper, dish_id: str, quantity: int = 1, replace_cart: bool = False
) -> dict[str, Any]:
    if not isinstance(quantity, int) or quantity < 1 or quantity > MAX_LINE_QUANTITY:
        raise AppError(ErrorCode.QUANTITY_LIMIT, f"Quantity must be between 1 and {MAX_LINE_QUANTITY}.", 422)
    dish = await get_dish(session, dish_id)
    assert_dish_allowed(dish, shopper)          # diet + allergens, always
    assert_open(dish.restaurant)
    cart = await _get_cart(session, shopper, lock=True)
    if cart.restaurant_id and cart.restaurant_id != dish.restaurant_id:
        existing = (await session.execute(
            select(CartItem.dish_id).where(CartItem.cart_id == cart.id).limit(1)
        )).first()
        if existing and not replace_cart:
            current = await session.get(Restaurant, cart.restaurant_id)
            raise AppError(
                ErrorCode.CART_RESTAURANT_CONFLICT,
                f"Your cart has items from {current.name if current else cart.restaurant_id}. "
                "A cart can only hold one restaurant; pass replace_cart=true to start a new cart.",
                409,
                details={"cart_restaurant_id": cart.restaurant_id, "dish_restaurant_id": dish.restaurant_id},
            )
        await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        await session.flush()
    if cart.restaurant_id is None:
        cart.restaurant_id = dish.restaurant_id
        await session.flush()
    line = (await session.execute(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id).with_for_update()
    )).scalar_one_or_none()
    if line is None:
        session.add(CartItem(cart_id=cart.id, dish_id=dish.id, restaurant_id=dish.restaurant_id, quantity=quantity))
    else:
        new_q = line.quantity + quantity
        if new_q > MAX_LINE_QUANTITY:
            raise AppError(ErrorCode.QUANTITY_LIMIT,
                           f"At most {MAX_LINE_QUANTITY} of one dish per order.", 422)
        line.quantity = new_q
    _bump(cart)
    await session.flush()
    view = await cart_view(session, shopper, cart)
    await session.commit()
    return {"added": {"dish_id": dish.id, "name": dish.name, "quantity": quantity}, "cart": view}


async def update_cart_item(session: AsyncSession, shopper: Shopper, dish_id: str, quantity: int) -> dict[str, Any]:
    if not isinstance(quantity, int) or quantity < 0 or quantity > MAX_LINE_QUANTITY:
        raise AppError(ErrorCode.QUANTITY_LIMIT, f"Quantity must be between 0 and {MAX_LINE_QUANTITY}.", 422)
    did = normalize_dish_id(dish_id)
    cart = await _get_cart(session, shopper, lock=True)
    line = (await session.execute(
        select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == did).with_for_update()
    )).scalar_one_or_none()
    if line is None:
        raise NotFound("Cart item")
    if quantity == 0:
        await session.delete(line)
    else:
        dish = await get_dish(session, did)
        assert_dish_allowed(dish, shopper)
        line.quantity = quantity
    await session.flush()
    await _reset_if_empty(session, cart)
    _bump(cart)
    await session.flush()
    view = await cart_view(session, shopper, cart)
    await session.commit()
    return {"cart": view}


async def remove_from_cart(session: AsyncSession, shopper: Shopper, dish_id: str) -> dict[str, Any]:
    return await update_cart_item(session, shopper, dish_id, 0)


async def clear_cart(session: AsyncSession, shopper: Shopper) -> dict[str, Any]:
    cart = await _get_cart(session, shopper, lock=True)
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    _bump(cart)
    await session.flush()
    view = await cart_view(session, shopper, cart)
    await session.commit()
    return {"cart": view}


async def _reset_if_empty(session: AsyncSession, cart: Cart) -> None:
    left = (await session.execute(select(CartItem.dish_id).where(CartItem.cart_id == cart.id).limit(1))).first()
    if left is None:
        cart.restaurant_id = None


async def view_cart(session: AsyncSession, shopper: Shopper) -> dict[str, Any]:
    view = await cart_view(session, shopper)
    await session.commit()  # persist a lazily-created empty cart
    return view


async def locked_cart_with_items(session: AsyncSession, shopper: Shopper) -> tuple[Cart, list[tuple[CartItem, Dish]]]:
    cart = await _get_cart(session, shopper, lock=True)
    return cart, await _items(session, cart)


async def empty_cart_in_tx(session: AsyncSession, cart: Cart) -> None:
    await session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    _bump(cart)
