"""Application settings, loaded from environment variables / backend/.env."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    app_env: str = "development"

    database_url: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/twiggy"
    db_pooler_transaction_mode: bool = False
    test_database_url: str | None = None

    dataset_dir: Path = Path("data/twiggy_genie_v1")

    jwt_secret: str = "change-me"
    jwt_access_ttl_minutes: int = Field(60, gt=0)
    jwt_issuer: str = "twiggy-genie"
    jwt_audience: str = "twiggy-api"

    # POST /api/eval/token
    eval_token_enabled: bool = True
    eval_token_ttl_hours: int = Field(720, gt=0)
    eval_token_rate_limit_per_minute: int = Field(300, gt=0)

    delivery_fee_rupees: int = Field(0, ge=0)
    high_value_threshold_rupees: int = Field(2000, gt=0)
    confirmation_ttl_seconds: int = Field(600, gt=0)
    enforce_open_hours: bool = False
    delivery_speed_kmph: float = Field(20.0, gt=0)
    road_distance_factor: float = Field(1.3, ge=1.0)

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    cors_origins: str = "http://localhost:5173"

    # Public URL of this API (used as the MCP auth issuer URL in metadata).
    public_base_url: str = "http://localhost:8000"
    # Comma-separated Host headers accepted on /mcp; "*" or empty = any (bearer auth, no cookies).
    mcp_allowed_hosts: str = "*"

    # Genie agent
    agent_max_steps: int = Field(8, ge=1, le=20)
    gemini_input_usd_per_mtok: float = 0.30
    gemini_output_usd_per_mtok: float = 2.50

    @field_validator("database_url")
    @classmethod
    def _asyncpg_url(cls, v: str) -> str:
        """Accept the postgres:// URLs that hosts hand out (Render, Neon, Supabase)."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                v = "postgresql+asyncpg://" + v[len(prefix):]
        base, _, query = v.partition("?")
        params = [p for p in query.split("&") if p and not p.startswith("channel_binding=")]
        params = [p.replace("sslmode=", "ssl=", 1) if p.startswith("sslmode=") else p for p in params]
        return base + ("?" + "&".join(params) if params else "")

    @field_validator("dataset_dir")
    @classmethod
    def _resolve_dataset_dir(cls, v: Path) -> Path:
        return v if v.is_absolute() else (REPO_ROOT / v).resolve()

    @model_validator(mode="after")
    def _production_secrets(self) -> "Settings":
        if self.app_env == "production" and (
            self.jwt_secret in ("", "change-me") or len(self.jwt_secret) < 32
        ):
            raise ValueError("JWT_SECRET must be set to a strong value (>= 32 chars) in production")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
