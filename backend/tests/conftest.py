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


def _skip_or_fail(reason: str) -> None:
    """Skip DB tests when no DB is configured, unless REQUIRE_DB=1 (then fail loudly)."""
    if os.environ.get("REQUIRE_DB") == "1":
        pytest.fail(f"REQUIRE_DB=1 but {reason}", pytrace=False)
    pytest.skip(reason)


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
        _skip_or_fail("TEST_DATABASE_URL not set")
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
        _skip_or_fail(f"test database unreachable: {e}")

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


# ---------------------------------------------------------------- API client
@pytest.fixture
async def client(db_engine: AsyncEngine):
    """HTTP client against the real app, wired to the test database."""
    import httpx

    from app.api.routers.eval import get_limiter
    from app.db.session import get_db
    from app.main import app

    maker = async_sessionmaker(db_engine, expire_on_commit=False)

    async def _get_db():
        async with maker() as s:
            yield s

    app.dependency_overrides[get_db] = _get_db
    get_limiter().reset()
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def db_session_maker(db_engine: AsyncEngine):
    return async_sessionmaker(db_engine, expire_on_commit=False)
