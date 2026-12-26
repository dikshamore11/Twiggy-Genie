"""POST /api/eval/token: a fresh, isolated evaluation user per request."""

from __future__ import annotations

import uuid
from datetime import timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.enums import DietType, TokenKind
from app.db.models import Address, User
from app.schemas.eval import EvalTokenRequest
from app.services import catalog_service, token_service

EVAL_EMAIL_DOMAIN = "eval.twiggy-genie.invalid"  # RFC 2606: can never receive mail


async def create_eval_token(session: AsyncSession, req: EvalTokenRequest) -> str:
    """Create user + default address + token in one transaction; return the token."""
    settings = get_settings()
    city = await catalog_service.resolve_city(session, req.city)
    user_id = uuid.uuid4()

    user = User(
        id=user_id,
        email=f"eval-{user_id.hex}@{EVAL_EMAIL_DOMAIN}",
        password_hash=None,  # cannot log in with a password; token only
        name="Evaluation user",
        diet=DietType(req.diet),
        allergens=list(req.allergens),
        city=city.city,
        default_budget=req.budget,
        is_eval_user=True,
    )
    session.add(user)
    await session.flush()
    # Default delivery address at the city centre so ETA/preview work immediately.
    session.add(Address(
        user_id=user_id, label="Eval address", line1=f"City centre, {city.city}",
        city=city.city, lat=city.lat, lng=city.lng, is_default=True,
    ))
    _, token = await token_service.create_token(
        session, user_id, TokenKind.eval, "eval", timedelta(hours=settings.eval_token_ttl_hours),
        commit=False,
    )
    await session.commit()
    return token
