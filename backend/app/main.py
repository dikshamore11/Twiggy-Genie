"""FastAPI entrypoint: REST API (M1/M2), MCP server at /mcp (M3), Genie agent (M4)."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from sqlalchemy import text

from app.api.routers import auth, chat, commerce, eval as eval_router, meta, profile, tokens
from app.config import get_settings
from app.core.errors import install_error_handlers
from app.db.session import dispose_engine, get_sessionmaker
from app.mcp_server.asgi_fix import FixedLengthResponses
from app.mcp_server.server import build_mcp_server, transport_security

logging.basicConfig(level=logging.INFO)


def create_app() -> FastAPI:
    settings = get_settings()
    mcp = build_mcp_server()
    mcp_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,       # every request is authenticated on its own; scales horizontally
        json_response=True,       # plain JSON replies (see app/mcp_server/asgi_fix.py)
        transport_security=transport_security(),
    )

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        async with mcp.session_manager.run():
            yield
        await dispose_engine()

    app = FastAPI(title="Twiggy Genie API", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Mcp-Session-Id", "WWW-Authenticate"],
    )
    install_error_handlers(app)
    for r in (auth.router, profile.router, tokens.router, eval_router.router, meta.router, commerce.router,
              chat.router):
        app.include_router(r)

    @app.get("/health", tags=["ops"])
    async def health() -> dict:
        return {"status": "ok"}

    @app.get("/health/db", tags=["ops"])
    async def health_db() -> dict:
        async with get_sessionmaker()() as s:
            restaurants = (await s.execute(text("SELECT count(*) FROM restaurants"))).scalar_one()
            dishes = (await s.execute(text("SELECT count(*) FROM dishes"))).scalar_one()
        return {"status": "ok", "restaurants": restaurants, "dishes": dishes}

    @app.get("/", include_in_schema=False)
    async def index() -> FileResponse:
        return FileResponse(Path(__file__).parent / "static" / "index.html")

    app.state.mcp = mcp
    # Mounted last so every /api route wins; serves POST/GET/DELETE /mcp.
    app.mount("/", FixedLengthResponses(mcp_app))
    return app


app = create_app()
