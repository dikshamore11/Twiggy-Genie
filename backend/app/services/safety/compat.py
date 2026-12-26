"""Dietary and allergen compatibility: the single source of truth for food safety.

Every path that can put food in front of a user (search, menu marking,
add_to_cart, preview_order, place_order — Phase P2+) must call `check_dish`.
It is pure and deterministic; the AI agent's opinion is never trusted instead.

Allergen matching is deliberately conservative:
1. the dish's tagged allergens (dataset `allergens` list), and
2. allergen words in the dish *name* — covers allergens the dataset doesn't tag
   (a user allergic to "fish" must not get "Fish Fry", whose tag list is empty)
   and obvious synonyms ("paneer" -> dairy). False positives only hide a dish.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from functools import lru_cache

from app.domain.normalize import allergen_name_keywords

_DIET_ALLOWED_VEG_TYPES: dict[str, frozenset[str]] = {
    "veg": frozenset({"veg"}),
    "jain": frozenset({"veg"}),          # plus jain_friendly, checked below
    "eggetarian": frozenset({"veg", "egg"}),
    "nonveg": frozenset({"veg", "egg", "nonveg"}),
}


@dataclass(frozen=True)
class DishFacts:
    """The dataset fields compatibility depends on (works for ORM rows and dicts)."""

    name: str
    veg_type: str
    jain_friendly: bool
    allergens: tuple[str, ...]


@dataclass(frozen=True)
class Compatibility:
    ok: bool
    diet_ok: bool
    conflicting_allergens: tuple[str, ...] = ()
    reasons: tuple[str, ...] = field(default=())


@lru_cache(maxsize=1024)
def _name_pattern(keyword: str) -> re.Pattern[str]:
    # Whole word(s), case-insensitive, tolerant of singular/plural ("mushrooms" ~ "Mushroom").
    words = [w for w in re.split(r"[\s_]+", keyword.strip()) if w]
    if words and len(words[-1]) > 3 and words[-1].endswith("s") and not words[-1].endswith("ss"):
        words[-1] = words[-1][:-1]
    words = [re.escape(w) for w in words]
    phrase = r"[\s\-_]+".join(words)
    return re.compile(rf"(?<![^\W\d_]){phrase}(?:e?s)?(?![^\W\d_])", re.IGNORECASE)


def _name_mentions(name: str, allergen: str) -> bool:
    return any(_name_pattern(k).search(name) for k in allergen_name_keywords(allergen))


def check_dish(dish: DishFacts, diet: str, allergens: Iterable[str]) -> Compatibility:
    reasons: list[str] = []
    allowed = _DIET_ALLOWED_VEG_TYPES.get(diet)
    if allowed is None:  # unknown diet: fail closed
        diet_ok = False
        reasons.append(f"unknown diet '{diet}'")
    else:
        diet_ok = dish.veg_type in allowed and (diet != "jain" or dish.jain_friendly)
        if not diet_ok:
            if diet == "jain" and dish.veg_type == "veg":
                reasons.append("not Jain-friendly")
            else:
                reasons.append(f"{dish.veg_type} dish is not suitable for a {diet} diet")

    tagged = {a.lower() for a in dish.allergens}
    conflicts: list[str] = []
    for a in dict.fromkeys(a.lower() for a in allergens):
        if a in tagged:
            conflicts.append(a)
            reasons.append(f"contains {a}")
        elif _name_mentions(dish.name, a):
            conflicts.append(a)
            reasons.append(f"dish name indicates {a}")

    return Compatibility(
        ok=diet_ok and not conflicts, diet_ok=diet_ok,
        conflicting_allergens=tuple(conflicts), reasons=tuple(reasons),
    )


def facts(obj) -> DishFacts:
    """Build DishFacts from an ORM Dish, a dataset RawDish, or a dict."""
    get = obj.get if isinstance(obj, dict) else (lambda k: getattr(obj, k))
    vt = get("veg_type")
    return DishFacts(
        name=get("name"), veg_type=getattr(vt, "value", vt),
        jain_friendly=bool(get("jain_friendly")), allergens=tuple(get("allergens") or ()),
    )
