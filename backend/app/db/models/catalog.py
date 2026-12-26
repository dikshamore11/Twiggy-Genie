"""Catalog tables, seeded 1:1 from the dataset. Dataset ids are primary keys."""

from __future__ import annotations

from datetime import time

from sqlalchemy import (
    Boolean, CheckConstraint, Enum, Float, ForeignKey, Index, Integer, Numeric, SmallInteger,
    String, Text, Time, UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, allergen_array_check
from app.db.enums import VegType

veg_type_enum = Enum(VegType, name="veg_type", values_callable=lambda e: [m.value for m in e])


class Restaurant(Base):
    __tablename__ = "restaurants"

    # ---- dataset fields (unchanged) ----
    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    city: Mapped[str] = mapped_column(Text, nullable=False)
    cuisine: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)  # raw, untrusted
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Numeric(2, 1, asdecimal=False), nullable=False)
    open_hours: Mapped[str] = mapped_column(String(11), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False)
    price_band: Mapped[int] = mapped_column(SmallInteger, nullable=False)

    # ---- derived at seed time ----
    opens_at: Mapped[time] = mapped_column(Time, nullable=False)
    closes_at: Mapped[time] = mapped_column(Time, nullable=False)
    is_overnight: Mapped[bool] = mapped_column(Boolean, nullable=False)
    description_sanitized: Mapped[str] = mapped_column(Text, nullable=False)
    description_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False)

    dishes: Mapped[list[Dish]] = relationship(back_populates="restaurant", order_by="Dish.id")

    __table_args__ = (
        CheckConstraint("id ~ '^R[0-9]{3}$'", name="id_format"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="rating_range"),
        CheckConstraint("price_band BETWEEN 1 AND 4", name="price_band_range"),
        CheckConstraint("lat BETWEEN -90 AND 90 AND lng BETWEEN -180 AND 180", name="latlng_range"),
        Index("ix_restaurants_city_cuisine", "city", "cuisine"),
    )


class Dish(Base):
    __tablename__ = "dishes"

    # ---- dataset fields (unchanged) ----
    id: Mapped[str] = mapped_column(String(8), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        ForeignKey("restaurants.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    veg_type: Mapped[VegType] = mapped_column(veg_type_enum, nullable=False)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, nullable=False)
    spice_level: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    allergens: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False)
    price: Mapped[int] = mapped_column(Integer, nullable=False)  # rupees
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[float] = mapped_column(Numeric(2, 1, asdecimal=False), nullable=False)

    # ---- derived at seed time ----
    base_name: Mapped[str] = mapped_column(Text, nullable=False, index=True)
    variant: Mapped[str | None] = mapped_column(Text)

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")

    __table_args__ = (
        CheckConstraint("id ~ '^D[0-9]{4}$'", name="id_format"),
        CheckConstraint("spice_level BETWEEN 0 AND 5", name="spice_range"),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("prep_minutes > 0", name="prep_positive"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="rating_range"),
        CheckConstraint(allergen_array_check("allergens"), name="allergens_known"),
        CheckConstraint("NOT jain_friendly OR veg_type = 'veg'", name="jain_implies_veg"),
        Index("ix_dishes_allergens_gin", "allergens", postgresql_using="gin"),
        # Target for composite FKs that pin a dish to its restaurant (cart_items).
        UniqueConstraint("id", "restaurant_id", name="uq_dishes_id_restaurant"),
    )
