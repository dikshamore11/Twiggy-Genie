"""Normalisation of user-supplied diet, allergen and city values.

Inputs are lenient (case, spacing, plurals, common synonyms); outputs are the
canonical values used by the dataset and the database. Anything we cannot map
with confidence is rejected rather than guessed, because these values drive
safety decisions.
"""

from __future__ import annotations

import re
import unicodedata

from app.db.enums import ALLERGEN_VALUES, DietType

SUPPORTED_DIETS: tuple[str, ...] = tuple(d.value for d in DietType)

_DIET_ALIASES: dict[str, str] = {
    "veg": "veg", "vegetarian": "veg", "veggie": "veg",
    "jain": "jain",
    "eggetarian": "eggetarian", "egg": "eggetarian", "ovo vegetarian": "eggetarian",
    "ovovegetarian": "eggetarian", "eggitarian": "eggetarian",
    "nonveg": "nonveg", "non veg": "nonveg", "non vegetarian": "nonveg",
    "nonvegetarian": "nonveg", "omnivore": "nonveg", "any": "nonveg", "none": "nonveg",
}

# One input may expand to several canonical allergens ("nuts" -> both kinds):
# when unsure, the stricter reading protects the user.
_ALLERGEN_ALIASES: dict[str, tuple[str, ...]] = {
    "dairy": ("dairy",), "milk": ("dairy",), "lactose": ("dairy",), "cheese": ("dairy",),
    "paneer": ("dairy",), "butter": ("dairy",), "ghee": ("dairy",), "cream": ("dairy",),
    "curd": ("dairy",), "yogurt": ("dairy",), "yoghurt": ("dairy",),
    "gluten": ("gluten",), "wheat": ("gluten",), "maida": ("gluten",), "atta": ("gluten",),
    "soy": ("soy",), "soya": ("soy",), "soybean": ("soy",), "soybeans": ("soy",),
    "soy sauce": ("soy",),
    "peanut": ("peanut",), "peanuts": ("peanut",), "groundnut": ("peanut",),
    "groundnuts": ("peanut",), "moongphali": ("peanut",),
    "tree nut": ("tree_nut",), "tree nuts": ("tree_nut",), "treenut": ("tree_nut",),
    "treenuts": ("tree_nut",), "almond": ("tree_nut",), "almonds": ("tree_nut",),
    "cashew": ("tree_nut",), "cashews": ("tree_nut",), "walnut": ("tree_nut",),
    "walnuts": ("tree_nut",), "pistachio": ("tree_nut",), "pistachios": ("tree_nut",),
    "nut": ("peanut", "tree_nut"), "nuts": ("peanut", "tree_nut"),
    "egg": ("egg",), "eggs": ("egg",),
    "shellfish": ("shellfish",), "shell fish": ("shellfish",), "prawn": ("shellfish",),
    "prawns": ("shellfish",), "shrimp": ("shellfish",), "shrimps": ("shellfish",),
    "crab": ("shellfish",), "crabs": ("shellfish",), "lobster": ("shellfish",),
    "crustacean": ("shellfish",), "crustaceans": ("shellfish",), "seafood": ("shellfish",),
}
# Common Hindi names (Devanagari) for the dataset allergens.
_ALLERGEN_ALIASES.update({
    "मूंगफली": ("peanut",), "दूध": ("dairy",), "डेयरी": ("dairy",), "पनीर": ("dairy",),
    "अंडा": ("egg",), "अंडे": ("egg",), "गेहूं": ("gluten",), "सोया": ("soy",),
    "काजू": ("tree_nut",), "बादाम": ("tree_nut",), "झींगा": ("shellfish",),
})
for _a in ALLERGEN_VALUES:
    _ALLERGEN_ALIASES.setdefault(_a, (_a,))

_CITY_ALIASES: dict[str, str] = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "blr": "Bengaluru",
    "mumbai": "Mumbai", "bombay": "Mumbai",
    "delhi": "Delhi", "new delhi": "Delhi", "ncr": "Delhi",
    "hyderabad": "Hyderabad", "hyd": "Hyderabad",
    "chennai": "Chennai", "madras": "Chennai",
    "pune": "Pune", "poona": "Pune",
}


def _key(value: str) -> str:
    return re.sub(r"[\s_\-]+", " ", value.strip().lower())


def normalize_diet(value: str) -> str:
    v = _DIET_ALIASES.get(_key(value)) or _DIET_ALIASES.get(_key(value).replace(" ", ""))
    if v is None:
        raise ValueError(f"unsupported diet {value!r}; supported: {', '.join(SUPPORTED_DIETS)}")
    return v


MAX_ALLERGEN_LENGTH = 40
def allergen_token(value: str) -> str:
    """Case-insensitive canonical spelling for an allergen not in the dataset:
    'Sesame Seeds' / 'sesame-seeds' / ' SESAME_SEEDS ' -> 'sesame_seeds'.
    Letters, combining marks (e.g. Devanagari vowel signs) and digits are kept;
    every other run of characters becomes a single '_'."""
    out: list[str] = []
    for ch in value.strip().casefold():
        if unicodedata.category(ch)[0] in "LMN":
            out.append(ch)
        elif out and out[-1] != "_":
            out.append("_")
    return unicodedata.normalize("NFC", "".join(out).strip("_"))


def normalize_allergens(values: list[str] | None) -> list[str]:
    """Normalise allergens. Known names and synonyms map to the dataset's canonical
    allergens ("peanuts" -> "peanut", "nuts" -> peanut + tree_nut). Any other name is
    accepted and stored in a case-insensitive canonical form (allergen_token).

    Output: deduplicated; dataset allergens first in canonical order, then others sorted.
    Only malformed entries (non-strings, empty, too long) raise ValueError.
    """
    known: set[str] = set()
    other: set[str] = set()
    bad: list[str] = []
    for raw in values or []:
        if not isinstance(raw, str):
            bad.append(repr(raw))
            continue
        k = _key(raw)
        mapped = _ALLERGEN_ALIASES.get(k) or _ALLERGEN_ALIASES.get(k.replace(" ", "_"))
        if mapped is not None:
            known.update(mapped)
            continue
        token = allergen_token(raw)
        if not token or len(token) > MAX_ALLERGEN_LENGTH:
            bad.append(repr(raw))
        else:
            mapped = _ALLERGEN_ALIASES.get(token.replace("_", " "))
            (known.update(mapped) if mapped else other.add(token))
    if bad:
        raise ValueError(
            f"invalid allergen value(s) {bad}: each allergen must be a non-empty string "
            f"of at most {MAX_ALLERGEN_LENGTH} characters"
        )
    return [a for a in ALLERGEN_VALUES if a in known] + sorted(other)


def allergen_name_keywords(allergen: str) -> set[str]:
    """Words that, if present in a dish *name*, indicate this allergen.

    Defence in depth for allergens the dataset doesn't tag (e.g. 'fish' -> 'Fish Fry')
    and for synonyms of tagged ones ('paneer' for dairy). Errs on the side of exclusion.
    """
    words = {allergen.replace("_", " ")}
    words |= {alias for alias, targets in _ALLERGEN_ALIASES.items() if allergen in targets}
    return {w for w in words if w}


def normalize_city(value: str, supported: set[str] | None = None) -> str:
    k = _key(value)
    city = _CITY_ALIASES.get(k)
    if city is None and supported:
        city = next((c for c in supported if c.lower() == k), None)
    if city is None or (supported is not None and city not in supported):
        options = ", ".join(sorted(supported)) if supported else "a supported city"
        raise ValueError(f"unsupported city {value!r}; supported: {options}")
    return city
