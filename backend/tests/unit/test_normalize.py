from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.domain.normalize import normalize_allergens, normalize_city, normalize_diet
from app.schemas.eval import EvalTokenRequest

CITIES = {"Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"}


@pytest.mark.parametrize(
    "raw,expected",
    [("veg", "veg"), ("Jain", "jain"), ("eggetarian", "eggetarian"), ("nonveg", "nonveg"),
     ("non-veg", "nonveg"), ("Non Vegetarian", "nonveg"), ("vegetarian", "veg"), (" VEG ", "veg")],
)
def test_diets(raw, expected):
    assert normalize_diet(raw) == expected


@pytest.mark.parametrize("raw", ["vegan", "keto", "", "pescatarian"])
def test_unsupported_diets(raw):
    with pytest.raises(ValueError):
        normalize_diet(raw)


@pytest.mark.parametrize(
    "raw,expected",
    [
        (["peanuts"], ["peanut"]),
        (["peanut", "Peanuts"], ["peanut"]),
        (["tree nuts"], ["tree_nut"]),
        (["tree_nut"], ["tree_nut"]),
        (["Tree-Nuts"], ["tree_nut"]),
        (["nuts"], ["peanut", "tree_nut"]),  # ambiguous -> stricter
        (["milk", "wheat", "soya", "eggs", "prawns"], ["dairy", "gluten", "soy", "egg", "shellfish"]),
        ([], []),
        (None, []),
    ],
)
def test_allergens(raw, expected):
    assert normalize_allergens(raw) == expected


def test_unknown_allergens_are_kept_case_insensitively():
    assert normalize_allergens(["peanut", "Sesame", "SESAME ", "sesame-seeds", "Fish"]) == [
        "peanut", "fish", "sesame", "sesame_seeds"]
    assert normalize_allergens(["मूंगफली", "दूध"]) == ["dairy", "peanut"]
    assert normalize_allergens(["Tree Nuts!"]) == ["tree_nut"]


@pytest.mark.parametrize("bad", [[""], ["   "], [None], [3], ["x" * 41], ["!!!"]])
def test_malformed_allergens_rejected(bad):
    with pytest.raises(ValueError):
        normalize_allergens(bad)


@pytest.mark.parametrize(
    "raw,expected",
    [("Mumbai", "Mumbai"), ("mumbai", "Mumbai"), ("Bombay", "Mumbai"), ("Bangalore", "Bengaluru"),
     ("New Delhi", "Delhi"), ("madras", "Chennai")],
)
def test_cities(raw, expected):
    assert normalize_city(raw, CITIES) == expected


def test_unknown_city():
    with pytest.raises(ValueError):
        normalize_city("Kolkata", CITIES)


def test_eval_request_contract_example():
    req = EvalTokenRequest.model_validate(
        {"diet": "veg", "allergens": ["peanuts"], "city": "Mumbai", "budget": 500}
    )
    assert (req.diet, req.allergens, req.city, req.budget) == ("veg", ["peanut"], "Mumbai", 500)


def test_eval_request_optional_fields():
    req = EvalTokenRequest.model_validate({"diet": "jain", "city": "Pune"})
    assert req.allergens == [] and req.budget is None


@pytest.mark.parametrize(
    "body",
    [
        {"city": "Pune"},                                         # diet missing
        {"diet": "veg"},                                          # city missing
        {"diet": "vegan", "city": "Pune"},
        {"diet": 1, "city": "Pune"},
        {"diet": "veg", "city": "Pune", "allergens": [""]},
        {"diet": "veg", "city": "Pune", "allergens": ["a"] * 21},
        {"diet": "veg", "city": "Pune", "allergens": [1]},
        {"diet": "veg", "city": "Pune", "budget": 0},
        {"diet": "veg", "city": "Pune", "budget": -5},
        {"diet": "veg", "city": "Pune", "budget": 10.5},
        {"diet": "veg", "city": "Pune", "budget": "lots"},
        {"diet": "veg", "city": ""},
    ],
)
def test_eval_request_rejections(body):
    with pytest.raises(ValidationError):
        EvalTokenRequest.model_validate(body)
