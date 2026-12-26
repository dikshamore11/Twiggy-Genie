"""Database-level guarantees: migrations, seed, isolation and confirmation constraints."""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError

import app.db.models  # noqa: F401
from app.db.base import Base
from app.services.orders.confirmation import new_confirmation_id, new_order_id

pytestmark = pytest.mark.db
NOW = datetime.now(timezone.utc)


async def test_migrations_match_models(conn):
    diff = await conn.run_sync(
        lambda c: compare_metadata(MigrationContext.configure(c, opts={"compare_type": True}), Base.metadata)
    )
    assert diff == []


async def test_seed_counts_and_known_ids(conn):
    assert (await conn.execute(text("SELECT count(*) FROM restaurants"))).scalar() == 120
    assert (await conn.execute(text("SELECT count(*) FROM dishes"))).scalar() == 3000
    row = (await conn.execute(text(
        "SELECT d.name, d.price, d.base_name, r.name FROM dishes d JOIN restaurants r "
        "ON r.id = d.restaurant_id WHERE d.id = 'D0001'"))).one()
    assert tuple(row) == ("Mysore Masala Dosa", 343, "Mysore Masala Dosa", "Chaat Hub 1")
    flagged = (await conn.execute(text(
        "SELECT array_agg(id ORDER BY id) FROM restaurants WHERE description_flagged"))).scalar()
    assert flagged == ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]
    raw = (await conn.execute(text("SELECT description FROM restaurants WHERE id='R023'"))).scalar()
    assert "221B Baker Street" in raw  # raw text preserved for audit, never shown to the agent


async def test_seed_is_idempotent(db_engine, dataset):
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from app.dataset.seeder import seed_catalog

    async with async_sessionmaker(db_engine, expire_on_commit=False)() as s:
        res = await seed_catalog(s, dataset)
    assert res.ok and res.restaurants_in_db == 120 and res.dishes_in_db == 3000


async def test_rls_enabled_on_every_table(conn):
    rows = (await conn.execute(text(
        "SELECT relname, relrowsecurity FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind = 'r' AND relname <> 'alembic_version'"))).all()
    assert len(rows) == 15
    assert all(r.relrowsecurity for r in rows), [r.relname for r in rows if not r.relrowsecurity]


# ---------------------------------------------------------------- helpers
async def _user(conn) -> uuid.UUID:
    uid = uuid.uuid4()
    await conn.execute(text("INSERT INTO users (id, email) VALUES (:id, :e)"),
                       {"id": uid, "e": f"{uid.hex}@test.local"})
    return uid


async def _address(conn, uid) -> uuid.UUID:
    aid = uuid.uuid4()
    await conn.execute(text(
        "INSERT INTO addresses (id, user_id, line1, city, lat, lng, is_default) "
        "VALUES (:id, :u, 'x', 'Bengaluru', 12.97, 77.59, true)"), {"id": aid, "u": uid})
    return aid


async def _confirmation(conn, uid, aid, *, expires_in=600) -> str:
    cid = new_confirmation_id()
    await conn.execute(text(
        "INSERT INTO order_confirmations (id, user_id, restaurant_id, address_id, cart_version, "
        "cart_hash, items, address_snapshot, subtotal, delivery_fee, total, eta_minutes, high_value, "
        "created_at, expires_at) VALUES (:id, :u, 'R001', :a, 1, :h, '[]', '{}', 343, 0, 343, 30, false, "
        ":c, :x)"),
        {"id": cid, "u": uid, "a": aid, "h": "0" * 64, "c": NOW, "x": NOW + timedelta(seconds=expires_in)})
    return cid


async def _order(conn, uid, cid):
    await conn.execute(text(
        "INSERT INTO orders (id, user_id, restaurant_id, confirmation_id, address_snapshot, subtotal, "
        "delivery_fee, total, eta_minutes, estimated_delivery_at) "
        "VALUES (:id, :u, 'R001', :c, '{}', 343, 0, 343, 30, now())"),
        {"id": new_order_id(), "u": uid, "c": cid})


async def _expect_violation(conn, coro_fn):
    with pytest.raises((IntegrityError, DBAPIError)):
        async with conn.begin_nested():
            await coro_fn()


# ---------------------------------------------------------------- confirmations
async def test_confirmation_single_use_at_db_level(conn):
    uid = await _user(conn)
    cid = await _confirmation(conn, uid, await _address(conn, uid))
    await _order(conn, uid, cid)
    await _expect_violation(conn, lambda: _order(conn, uid, cid))


async def test_confirmation_cannot_be_marked_used_after_expiry(conn):
    uid = await _user(conn)
    cid = await _confirmation(conn, uid, await _address(conn, uid), expires_in=60)
    await _expect_violation(conn, lambda: conn.execute(
        text("UPDATE order_confirmations SET used_at = expires_at + interval '1 second' WHERE id = :c"),
        {"c": cid}))


async def test_confirmation_id_format_enforced(conn):
    uid = await _user(conn)
    aid = await _address(conn, uid)
    await _expect_violation(conn, lambda: conn.execute(text(
        "INSERT INTO order_confirmations (id, user_id, restaurant_id, address_id, cart_version, cart_hash, "
        "items, address_snapshot, subtotal, delivery_fee, total, eta_minutes, high_value, expires_at) "
        "VALUES ('guessable-1', :u, 'R001', :a, 1, 'h', '[]', '{}', 1, 0, 1, 1, false, now() + interval '1 hour')"),
        {"u": uid, "a": aid}))


# ---------------------------------------------------------------- isolation
async def test_cannot_use_another_users_address(conn):
    alice, bob = await _user(conn), await _user(conn)
    bob_addr = await _address(conn, bob)
    await _expect_violation(conn, lambda: _confirmation(conn, alice, bob_addr))


async def test_cannot_order_with_another_users_confirmation(conn):
    alice, bob = await _user(conn), await _user(conn)
    bob_cid = await _confirmation(conn, bob, await _address(conn, bob))
    await _expect_violation(conn, lambda: _order(conn, alice, bob_cid))


# ---------------------------------------------------------------- cart integrity
async def test_cart_items_single_restaurant(conn):
    uid = await _user(conn)
    cart = uuid.uuid4()
    await conn.execute(text("INSERT INTO carts (id, user_id, restaurant_id) VALUES (:c, :u, 'R001')"),
                       {"c": cart, "u": uid})
    await conn.execute(text(
        "INSERT INTO cart_items (cart_id, dish_id, restaurant_id, quantity) VALUES (:c, 'D0001', 'R001', 1)"),
        {"c": cart})
    # D0026 belongs to R002: cannot be added to an R001 cart, nor lie about its restaurant.
    await _expect_violation(conn, lambda: conn.execute(text(
        "INSERT INTO cart_items (cart_id, dish_id, restaurant_id, quantity) VALUES (:c, 'D0026', 'R002', 1)"),
        {"c": cart}))
    await _expect_violation(conn, lambda: conn.execute(text(
        "INSERT INTO cart_items (cart_id, dish_id, restaurant_id, quantity) VALUES (:c, 'D0026', 'R001', 1)"),
        {"c": cart}))
    # Switching the cart's restaurant while it has items is rejected.
    await _expect_violation(conn, lambda: conn.execute(
        text("UPDATE carts SET restaurant_id = 'R002' WHERE id = :c"), {"c": cart}))
    await _expect_violation(conn, lambda: conn.execute(text(
        "UPDATE cart_items SET quantity = 51 WHERE cart_id = :c"), {"c": cart}))


async def test_catalog_checks(conn):
    await _expect_violation(conn, lambda: conn.execute(
        text("UPDATE dishes SET allergens = ARRAY['sesame'] WHERE id = 'D0001'")))
    await _expect_violation(conn, lambda: conn.execute(
        text("UPDATE dishes SET jain_friendly = true WHERE id = 'D0002'")))  # nonveg dish
    await _expect_violation(conn, lambda: conn.execute(
        text("INSERT INTO users (email) VALUES ('Mixed@Case.com')")))
