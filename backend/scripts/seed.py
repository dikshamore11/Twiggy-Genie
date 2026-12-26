"""Inspect the dataset and seed the catalog.

Usage (from backend/):
    python -m scripts.seed --inspect-only     # validate dataset, no DB needed
    python -m scripts.seed                    # validate + upsert + verify (uses DATABASE_URL)
    python -m scripts.seed --database-url postgresql+asyncpg://...

Exit code is non-zero on any validation error or DB mismatch.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.dataset.loader import DatasetError, inspect_dataset, load_dataset  # noqa: E402


def _print_report(report) -> None:
    print("== Dataset inspection ==")
    print(f"dir: {get_settings().dataset_dir}")
    print("counts:", json.dumps(report.counts))
    for k, v in report.facts.items():
        print(f"  {k}: {json.dumps(v, default=str)}")
    for w in report.warnings:
        print("WARNING:", w)
    for e in report.errors:
        print("ERROR:", e)


async def _seed(database_url: str | None) -> int:
    from app.dataset.seeder import seed_catalog
    from app.db.session import make_engine
    from sqlalchemy.ext.asyncio import async_sessionmaker

    ds = load_dataset(get_settings().dataset_dir)
    engine = make_engine(database_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as session:
            res = await seed_catalog(session, ds)
    finally:
        await engine.dispose()

    print("\n== Seed result ==")
    print(f"restaurants upserted: {res.restaurants_upserted}  in db: {res.restaurants_in_db}")
    print(f"dishes upserted:      {res.dishes_upserted}  in db: {res.dishes_in_db}")
    print(f"injection-flagged:    {res.flagged_injections}")
    print(f"closed (is_open=false): {res.closed_restaurants}")
    print(f"overnight hours:      {res.overnight_restaurants}")
    if res.extra_db_restaurants or res.extra_db_dishes:
        print(f"WARNING rows in DB not in dataset: {res.extra_db_restaurants} {res.extra_db_dishes[:10]}")
    if res.mismatches:
        print(f"ERROR {len(res.mismatches)} mismatches, first: {res.mismatches[:10]}")
        return 1
    print("verification: all dataset rows match the database")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--inspect-only", action="store_true")
    ap.add_argument("--database-url", default=None)
    args = ap.parse_args()

    report = inspect_dataset(get_settings().dataset_dir)
    _print_report(report)
    if not report.ok:
        return 1
    if args.inspect_only:
        return 0
    try:
        return asyncio.run(_seed(args.database_url))
    except DatasetError as e:
        print("ERROR:", e)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
