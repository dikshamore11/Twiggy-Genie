"""Domain enums shared by DB models, API schemas and services."""

from __future__ import annotations

import enum

from app.dataset.schemas import ALLERGENS


class DietType(str, enum.Enum):
    # Values match the competition contract (POST /api/eval/token) exactly.
    veg = "veg"
    eggetarian = "eggetarian"  # veg + egg dishes
    nonveg = "nonveg"
    jain = "jain"


class VegType(str, enum.Enum):
    veg = "veg"
    egg = "egg"
    nonveg = "nonveg"


class OrderStatus(str, enum.Enum):
    placed = "placed"
    accepted = "accepted"
    preparing = "preparing"
    out_for_delivery = "out_for_delivery"
    delivered = "delivered"
    cancelled = "cancelled"


class TokenKind(str, enum.Enum):
    mcp = "mcp"    # personal access token created by the user for MCP clients
    eval = "eval"  # token issued by POST /api/eval/token


ALLERGEN_VALUES: tuple[str, ...] = ALLERGENS
