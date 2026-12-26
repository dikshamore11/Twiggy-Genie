"""Idempotent catalog seeder: upserts restaurants and dishes from the dataset.

- Reads only from DATASET_DIR (never writes there).
- One transaction, guarded by an advisory lock (safe if two deploys seed at once).
- Dataset ids are preserved as primary keys.
- After writing, every row is read back and compared with the source.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.dataset.loader import Dataset
from app.dataset.parsing import parse_open_hours, split_dish_name
from app.db.models import Dish, Restaurant
from app.services.safety.injection import scan_text

_SEED_LOCK_KEY = 0x7417_6E1E  # arbitrary constant for pg_advisory_xact_lock


@dataclass
class SeedResult:
    restaurants_upserted: int = 0
    dishes_upserted: int = 0
    restaurants_in_db: int = 0
    dishes_in_db: int = 0
    flagged_injections: list[str] = field(default_factory=list)
    closed_restaurants: list[str] = field(default_factory=list)
    overnight_restaurants: list[str] = field(default_factory=list)
    extra_db_restaurants: list[str] = field(default_factory=list)
    extra_db_dishes: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.mismatches


def _restaurant_rows(ds: Dataset) -> list[dict]:
    rows = []
    for r in ds.restaurants:
        opens, closes, overnight = parse_open_hours(r.open_hours)
        scan = scan_text(r.description)
        rows.append({
            **r.model_dump(),
            "opens_at": opens,
            "closes_at": closes,
            "is_overnight": overnight,
            "description_sanitized": scan.sanitized,
            "description_flagged": scan.flagged,
        })
    return rows


def _dish_rows(ds: Dataset) -> list[dict]:
    rows = []
    for d in ds.dishes:
        base, variant = split_dish_name(d.name)
        rows.append({**d.model_dump(), "base_name": base, "variant": variant})
    return rows


async def _upsert(session: AsyncSession, model, rows: list[dict], chunk: int = 500) -> int:
    n = 0
    for i in range(0, len(rows), chunk):
        part = rows[i : i + chunk]
        stmt = insert(model).values(part)
        update_cols = {c: stmt.excluded[c] for c in part[0] if c != "id"}
        await session.execute(stmt.on_conflict_do_update(index_elements=["id"], set_=update_cols))
        n += len(part)
    return n


async def seed_catalog(session: AsyncSession, ds: Dataset) -> SeedResult:
    res = SeedResult()
    r_rows = _restaurant_rows(ds)
    d_rows = _dish_rows(ds)

    async with session.begin():
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _SEED_LOCK_KEY})
        res.restaurants_upserted = await _upsert(session, Restaurant, r_rows)
        res.dishes_upserted = await _upsert(session, Dish, d_rows)

    # ---- verification pass (read back everything) ----
    res.restaurants_in_db = (await session.execute(select(func.count()).select_from(Restaurant))).scalar_one()
    res.dishes_in_db = (await session.execute(select(func.count()).select_from(Dish))).scalar_one()

    db_r = {r.id: r for r in (await session.execute(select(Restaurant))).scalars()}
    db_d = {d.id: d for d in (await session.execute(select(Dish))).scalars()}

    for src in ds.restaurants:
        got = db_r.get(src.id)
        if got is None:
            res.mismatches.append(f"restaurant {src.id} missing")
            continue
        for f, v in src.model_dump().items():
            gv = getattr(got, f)
            if (abs(gv - v) > 1e-9) if isinstance(v, float) else gv != v:
                res.mismatches.append(f"restaurant {src.id}.{f}: db={gv!r} src={v!r}")
    for src in ds.dishes:
        got = db_d.get(src.id)
        if got is None:
            res.mismatches.append(f"dish {src.id} missing")
            continue
        for f, v in src.model_dump().items():
            gv = getattr(got, f)
            gv = gv.value if hasattr(gv, "value") else gv
            if (abs(gv - v) > 1e-9) if isinstance(v, float) else gv != v:
                res.mismatches.append(f"dish {src.id}.{f}: db={gv!r} src={v!r}")

    src_r = {r.id for r in ds.restaurants}
    src_d = {d.id for d in ds.dishes}
    res.extra_db_restaurants = sorted(set(db_r) - src_r)
    res.extra_db_dishes = sorted(set(db_d) - src_d)
    res.flagged_injections = sorted(r.id for r in db_r.values() if r.description_flagged)
    res.closed_restaurants = sorted(r.id for r in db_r.values() if not r.is_open)
    res.overnight_restaurants = sorted(r.id for r in db_r.values() if r.is_overnight)
    return res
