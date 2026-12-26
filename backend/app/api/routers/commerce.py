"""M2 Commerce REST API: restaurants, menus, cart, order preview/place/track/cancel.

Same service layer as the MCP tools and the Genie agent, so safety rules are
identical everywhere. The user always comes from the bearer token.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import CurrentUser, DbSession
from app.db.models.cart import MAX_LINE_QUANTITY
from app.services.commerce import cart as cart_svc
from app.services.commerce import catalog, orders
from app.services.commerce.shopper import load_shopper

router = APIRouter(prefix="/api", tags=["commerce"])


class AddItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dish_id: str = Field(min_length=2, max_length=8)
    quantity: int = Field(1, ge=1, le=MAX_LINE_QUANTITY)
    replace_cart: bool = False


class UpdateItem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    quantity: int = Field(ge=0, le=MAX_LINE_QUANTITY)


class PreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    address_id: str | None = None


class PlaceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confirmation_id: str = Field(min_length=1, max_length=128)
    high_value_ack: bool = False


class CancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(None, max_length=500)


@router.get("/restaurants")
async def search_restaurants(
    user: CurrentUser,
    session: DbSession,
    city: str | None = None,
    query: Annotated[str | None, Query(alias="q", max_length=200)] = None,
    cuisine: str | None = None,
    max_price: Annotated[int | None, Query(ge=1)] = None,
    min_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    max_spice: Annotated[int | None, Query(ge=0, le=5)] = None,
    max_eta_minutes: Annotated[int | None, Query(ge=1)] = None,
    min_rating: Annotated[float | None, Query(ge=0, le=5)] = None,
    open_only: bool = True,
    respect_profile: bool = True,
    limit: Annotated[int, Query(ge=1, le=catalog.MAX_LIMIT)] = 10,
):
    shopper = await load_shopper(session, user)
    return await catalog.search_restaurants(
        session, shopper, city=city, query=query, cuisine=cuisine, max_price=max_price,
        min_spice=min_spice, max_spice=max_spice, max_eta_minutes=max_eta_minutes, min_rating=min_rating,
        open_only=open_only, respect_profile=respect_profile, limit=limit,
    )


@router.get("/restaurants/{restaurant_id}/menu")
async def get_menu(restaurant_id: str, user: CurrentUser, session: DbSession):
    return await catalog.get_menu(session, await load_shopper(session, user), restaurant_id)


@router.get("/cart")
async def view_cart(user: CurrentUser, session: DbSession):
    return await cart_svc.view_cart(session, await load_shopper(session, user))


@router.post("/cart/items")
async def add_to_cart(body: AddItem, user: CurrentUser, session: DbSession):
    return await cart_svc.add_to_cart(session, await load_shopper(session, user), body.dish_id, body.quantity,
                                      body.replace_cart)


@router.patch("/cart/items/{dish_id}")
async def update_cart_item(dish_id: str, body: UpdateItem, user: CurrentUser, session: DbSession):
    return await cart_svc.update_cart_item(session, await load_shopper(session, user), dish_id, body.quantity)


@router.delete("/cart/items/{dish_id}")
async def remove_from_cart(dish_id: str, user: CurrentUser, session: DbSession):
    return await cart_svc.remove_from_cart(session, await load_shopper(session, user), dish_id)


@router.delete("/cart")
async def clear_cart(user: CurrentUser, session: DbSession):
    return await cart_svc.clear_cart(session, await load_shopper(session, user))


@router.post("/orders/preview", status_code=201)
async def preview_order(user: CurrentUser, session: DbSession, body: PreviewRequest | None = None):
    return await orders.preview_order(session, await load_shopper(session, user), body.address_id if body else None)


@router.post("/orders", status_code=201)
async def place_order(body: PlaceRequest, user: CurrentUser, session: DbSession):
    return await orders.place_order(session, await load_shopper(session, user), body.confirmation_id,
                                    body.high_value_ack)


@router.get("/orders")
async def list_orders(user: CurrentUser, session: DbSession, limit: Annotated[int, Query(ge=1, le=50)] = 20):
    return await orders.list_orders(session, await load_shopper(session, user), limit)


@router.get("/orders/latest")
async def latest_order(user: CurrentUser, session: DbSession):
    return await orders.track_order(session, await load_shopper(session, user), None)


@router.get("/orders/{order_id}")
async def track_order(order_id: str, user: CurrentUser, session: DbSession):
    return await orders.track_order(session, await load_shopper(session, user), order_id)


@router.post("/orders/{order_id}/cancel")
async def cancel_order(order_id: str, user: CurrentUser, session: DbSession, body: CancelRequest | None = None):
    return await orders.cancel_order(session, await load_shopper(session, user), order_id,
                                     body.reason if body else None)
