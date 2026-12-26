"""Shared fixtures.

Unit tests need nothing. Tests marked `db` need TEST_DATABASE_URL; the schema of
that database is dropped and rebuilt from the Alembic migrations, then seeded.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from app.config import BACKEND_DIR, get_settings
from app.dataset.loader import Dataset, load_dataset


@pytest.fixture(scope="session")
def dataset_dir() -> Path:
    return get_settings().dataset_dir


@pytest.fixture(scope="session")
def dataset(dataset_dir: Path) -> Dataset:
    return load_dataset(dataset_dir)


def dataset_fingerprint(dataset_dir: Path) -> dict[str, str]:
    return {
        p.name: hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(dataset_dir.iterdir()) if p.is_file()
    }


def _test_db_url() -> str | None:
    return os.environ.get("TEST_DATABASE_URL") or get_settings().test_database_url


def _alembic_upgrade(sync_conn) -> None:
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    cfg.attributes["connection"] = sync_conn
    command.upgrade(cfg, "head")


@pytest.fixture(scope="session")
async def db_engine(dataset: Dataset, dataset_dir: Path) -> AsyncEngine:
    url = _test_db_url()
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    from app.dataset.seeder import seed_catalog
    from app.db.session import make_engine

    engine = make_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
        async with engine.begin() as conn:
            await conn.run_sync(_alembic_upgrade)
    except OSError as e:  # DB not running
        pytest.skip(f"test database unreachable: {e}")

    before = dataset_fingerprint(dataset_dir)
    async with async_sessionmaker(engine, expire_on_commit=False)() as s:
        result = await seed_catalog(s, dataset)
    assert result.ok, result.mismatches[:5]
    assert dataset_fingerprint(dataset_dir) == before, "seeding modified the dataset files"

    yield engine
    await engine.dispose()


@pytest.fixture
async def conn(db_engine: AsyncEngine):
    """A connection inside a transaction that is always rolled back."""
    async with db_engine.connect() as c:
        tx = await c.begin()
        try:
            yield c
        finally:
            await tx.rollback()
