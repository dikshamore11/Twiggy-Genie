"""Order confirmation IDs: generation, fingerprinting and validation rules.

Lifecycle: preview_order creates a confirmation bound to (user, cart version,
cart fingerprint, address) with an expiry. place_order must present it while
it is live; it is consumed exactly once inside the order transaction (row lock
+ `used_at` + UNIQUE(orders.confirmation_id) + CHECK(used_at <= expires_at)).
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

CONFIRMATION_PREFIX = "cnf_"
ORDER_PREFIX = "ord_"
_CONFIRMATION_RE = re.compile(r"^cnf_[A-Za-z0-9_-]{32,}$")


class ConfirmationErrorCode:
    INVALID = "CONFIRMATION_INVALID"    # malformed, unknown, or not owned by caller
    EXPIRED = "CONFIRMATION_EXPIRED"
    USED = "CONFIRMATION_USED"
    STALE = "CONFIRMATION_STALE"        # cart changed after preview


class ConfirmationError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


class ConfirmationLike(Protocol):
    user_id: uuid.UUID
    expires_at: datetime
    used_at: datetime | None
    cart_version: int
    cart_hash: str


def new_confirmation_id() -> str:
    """'cnf_' + 192 bits of CSPRNG randomness (32 url-safe chars)."""
    return CONFIRMATION_PREFIX + secrets.token_urlsafe(24)


def new_order_id() -> str:
    return ORDER_PREFIX + secrets.token_urlsafe(12)


def is_well_formed(confirmation_id: object) -> bool:
    return isinstance(confirmation_id, str) and bool(_CONFIRMATION_RE.match(confirmation_id))


def expiry_from(now: datetime, ttl_seconds: int) -> datetime:
    return now + timedelta(seconds=ttl_seconds)


@dataclass(frozen=True)
class CartLine:
    dish_id: str
    quantity: int
    unit_price: int


def cart_fingerprint(restaurant_id: str, lines: Iterable[CartLine], address_id: uuid.UUID) -> str:
    """Stable SHA-256 over what the user saw in the preview."""
    payload = {
        "r": restaurant_id,
        "a": str(address_id),
        "l": sorted([ln.dish_id, ln.quantity, ln.unit_price] for ln in lines),
    }
    return hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def validate_confirmation(
    conf: ConfirmationLike | None,
    *,
    user_id: uuid.UUID,
    now: datetime,
    current_cart_version: int,
    current_cart_hash: str,
) -> None:
    """Raise ConfirmationError unless `conf` may be used by `user_id` right now.

    Unknown and foreign confirmations raise the same INVALID error, so callers
    cannot probe other users' IDs.
    """
    if conf is None or conf.user_id != user_id:
        raise ConfirmationError(ConfirmationErrorCode.INVALID, "Confirmation ID is not valid.")
    if conf.used_at is not None:
        raise ConfirmationError(
            ConfirmationErrorCode.USED, "This confirmation ID was already used."
        )
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    if now >= conf.expires_at:
        raise ConfirmationError(
            ConfirmationErrorCode.EXPIRED, "Confirmation expired. Preview the order again."
        )
    if conf.cart_version != current_cart_version or conf.cart_hash != current_cart_hash:
        raise ConfirmationError(
            ConfirmationErrorCode.STALE, "Cart changed since preview. Preview the order again."
        )
