from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import DbSession
from app.db.enums import ALLERGEN_VALUES
from app.domain.normalize import SUPPORTED_DIETS
from app.schemas.catalog import CityOut
from app.services import catalog_service

router = APIRouter(prefix="/api", tags=["meta"])


@router.get("/cities", response_model=list[CityOut])
async def cities(session: DbSession):
    return [CityOut(**c.__dict__) for c in await catalog_service.list_cities(session)]


@router.get("/meta/options")
async def options() -> dict:
    """Values the UI can offer for diet and allergens."""
    return {"diets": list(SUPPORTED_DIETS), "allergens": list(ALLERGEN_VALUES)}
