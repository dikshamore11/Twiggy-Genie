"""POST /api/eval/token — exact competition contract.

Request:  {"diet": "veg", "allergens": ["peanuts"], "city": "Mumbai", "budget": 500}
Response: {"token": "generated_bearer_token"}
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from app.schemas.common import Allergens, Budget, CityName, Diet


class EvalTokenRequest(BaseModel):
    # Unknown extra keys are ignored (never required, never stored).
    model_config = ConfigDict(extra="ignore")

    diet: Diet
    city: CityName
    allergens: Allergens = []
    budget: Budget | None = None


class EvalTokenResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    token: str
