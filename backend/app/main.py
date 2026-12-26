"""FastAPI entrypoint. Routers, MCP mount and agent are added in later phases."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import get_settings
from app.db.session import dispose_engine, get_sessionmaker


@asynccontextmanager
async def lifespan(_: FastAPI):
    yield
    await dispose_engine()


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="Twiggy Genie API", version="0.1.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.get("/health", tags=["ops"])
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/health/db", tags=["ops"])
    async def health_db() -> dict:
        async with get_sessionmaker()() as s:
            restaurants = (await s.execute(text("SELECT count(*) FROM restaurants"))).scalar_one()
            dishes = (await s.execute(text("SELECT count(*) FROM dishes"))).scalar_one()
        return {"status": "ok", "restaurants": restaurants, "dishes": dishes}

    return app


app = create_app()
