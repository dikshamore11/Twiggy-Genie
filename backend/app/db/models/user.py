"""Users, profile data, addresses and API tokens."""

from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean, CheckConstraint, DateTime, Enum, Float, ForeignKey, Index, Integer, String, Text,
    UniqueConstraint, text,
)
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin
from app.db.enums import DietType, TokenKind

diet_type_enum = Enum(DietType, name="diet_type", values_callable=lambda e: [m.value for m in e])
token_kind_enum = Enum(TokenKind, name="token_kind", values_callable=lambda e: [m.value for m in e])


class User(CreatedAtMixin, Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), nullable=False)
    password_hash: Mapped[str | None] = mapped_column(Text)  # null for eval-only users
    name: Mapped[str] = mapped_column(String(120), nullable=False, server_default="")
    diet: Mapped[DietType] = mapped_column(
        diet_type_enum, nullable=False, server_default=DietType.nonveg.value
    )
    allergens: Mapped[list[str]] = mapped_column(
        ARRAY(Text), nullable=False, server_default=text("'{}'::text[]")
    )
    city: Mapped[str | None] = mapped_column(Text)  # profile city (eval contract field)
    default_budget: Mapped[int | None] = mapped_column(Integer)
    is_eval_user: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")

    addresses: Mapped[list[Address]] = relationship(back_populates="user")

    __table_args__ = (
        CheckConstraint("email = lower(email)", name="email_lowercase"),
        # Users may list allergens beyond the dataset's 7 (stored normalised, see
        # app.domain.normalize); only the list size is bounded here.
        CheckConstraint("cardinality(allergens) <= 20", name="allergens_bounded"),
        CheckConstraint("default_budget IS NULL OR default_budget > 0", name="budget_positive"),
        Index("uq_users_email", "email", unique=True),
    )


class Address(CreatedAtMixin, Base):
    __tablename__ = "addresses"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    label: Mapped[str] = mapped_column(String(40), nullable=False, server_default="Home")
    line1: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str] = mapped_column(Text, nullable=False)
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    # Soft delete keeps past confirmations/orders referentially intact.
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped[User] = relationship(back_populates="addresses")

    __table_args__ = (
        # Target for composite FKs that pin an address to its owner.
        UniqueConstraint("id", "user_id", name="uq_addresses_id_user"),
        CheckConstraint("lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180", name="latlng_range"),
        # At most one live default address per user.
        Index(
            "uq_addresses_one_default", "user_id", unique=True,
            postgresql_where=text("is_default AND deleted_at IS NULL"),
        ),
    )


class ApiToken(CreatedAtMixin, Base):
    """Opaque bearer tokens (MCP personal tokens, eval tokens). Only a SHA-256 hash is stored."""

    __tablename__ = "api_tokens"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    kind: Mapped[TokenKind] = mapped_column(token_kind_enum, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False, server_default="")
    token_prefix: Mapped[str] = mapped_column(String(16), nullable=False)  # shown in UI
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        CheckConstraint("length(token_hash) = 64", name="hash_len"),
    )

