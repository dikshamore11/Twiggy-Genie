from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pytest

from app.services.orders.confirmation import (
    CartLine, ConfirmationError, ConfirmationErrorCode as C, cart_fingerprint, expiry_from,
    is_well_formed, new_confirmation_id, validate_confirmation,
)

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
USER = uuid.uuid4()
ADDR = uuid.uuid4()


@dataclass
class Conf:
    user_id: uuid.UUID
    expires_at: datetime
    used_at: datetime | None
    cart_version: int
    cart_hash: str


def _conf(**kw) -> Conf:
    base = dict(user_id=USER, expires_at=expiry_from(NOW, 600), used_at=None, cart_version=3, cart_hash="h")
    base.update(kw)
    return Conf(**base)


def _check(conf, *, user=USER, now=NOW, version=3, h="h"):
    validate_confirmation(conf, user_id=user, now=now, current_cart_version=version, current_cart_hash=h)


def test_ids_are_well_formed_and_unique():
    ids = {new_confirmation_id() for _ in range(2000)}
    assert len(ids) == 2000
    assert all(is_well_formed(i) and len(i) >= 36 for i in ids)
    assert not is_well_formed("cnf_short")
    assert not is_well_formed("cnf_' OR 1=1 --aaaaaaaaaaaaaaaaaaaaaaaaaa")
    assert not is_well_formed(None)


def test_valid_confirmation_passes():
    _check(_conf())
    _check(_conf(), now=NOW + timedelta(seconds=599))


@pytest.mark.parametrize(
    "conf,kwargs,code",
    [
        (None, {}, C.INVALID),
        (_conf(user_id=uuid.uuid4()), {}, C.INVALID),           # someone else's
        (_conf(used_at=NOW), {}, C.USED),                        # single use
        (_conf(), {"now": NOW + timedelta(seconds=600)}, C.EXPIRED),  # boundary
        (_conf(), {"now": NOW + timedelta(days=1)}, C.EXPIRED),
        (_conf(), {"version": 4}, C.STALE),                     # cart edited
        (_conf(), {"h": "other"}, C.STALE),
    ],
)
def test_rejections(conf, kwargs, code):
    with pytest.raises(ConfirmationError) as e:
        _check(conf, **kwargs)
    assert e.value.code == code


def test_used_is_reported_before_expired():
    with pytest.raises(ConfirmationError) as e:
        _check(_conf(used_at=NOW), now=NOW + timedelta(days=1))
    assert e.value.code == C.USED


def test_fingerprint():
    a = [CartLine("D0001", 1, 343), CartLine("D0002", 2, 286)]
    assert cart_fingerprint("R001", a, ADDR) == cart_fingerprint("R001", list(reversed(a)), ADDR)
    assert cart_fingerprint("R001", a, ADDR) != cart_fingerprint("R001", [a[0], CartLine("D0002", 3, 286)], ADDR)
    assert cart_fingerprint("R001", a, ADDR) != cart_fingerprint("R001", [a[0], CartLine("D0002", 2, 300)], ADDR)
    assert cart_fingerprint("R001", a, ADDR) != cart_fingerprint("R001", a, uuid.uuid4())
