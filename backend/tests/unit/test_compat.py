"""Food-safety matcher, checked exhaustively against the real dataset."""

from __future__ import annotations

import pytest

from app.domain.normalize import normalize_allergens
from app.services.safety.compat import DishFacts, check_dish, facts


def dish(name="Veg Thali", veg_type="veg", jain=False, allergens=()):
    return DishFacts(name=name, veg_type=veg_type, jain_friendly=jain, allergens=tuple(allergens))


@pytest.mark.parametrize(
    "diet,veg_type,jain,ok",
    [
        ("veg", "veg", False, True), ("veg", "egg", False, False), ("veg", "nonveg", False, False),
        ("jain", "veg", True, True), ("jain", "veg", False, False), ("jain", "egg", False, False),
        ("eggetarian", "veg", False, True), ("eggetarian", "egg", False, True),
        ("eggetarian", "nonveg", False, False),
        ("nonveg", "nonveg", False, True), ("nonveg", "egg", False, True), ("nonveg", "veg", True, True),
        ("vegan", "veg", False, False),  # unknown diet fails closed
    ],
)
def test_diet_matrix(diet, veg_type, jain, ok):
    assert check_dish(dish(veg_type=veg_type, jain=jain), diet, []).diet_ok is ok


def test_tagged_allergen_conflict_case_insensitive():
    r = check_dish(dish(allergens=["peanut"]), "veg", ["PEANUT"])
    assert not r.ok and r.conflicting_allergens == ("peanut",)


@pytest.mark.parametrize(
    "name,user_allergen",
    [("Fish Fry", "fish"), ("Fish Fry (Coastal) (Combo)", "fish"), ("Egg Fried Rice", "egg"),
     ("Paneer Biryani", "dairy"), ("Kadai Paneer", "dairy"), ("Sesame Noodles", "sesame"),
     ("Mushroom Masala", "mushrooms"), ("Prawn Curry", "shellfish")],
)
def test_name_based_conflicts(name, user_allergen):
    # Even with an empty tag list, the dish name gives the allergen away.
    assert not check_dish(dish(name=name, veg_type="nonveg"), "nonveg", [user_allergen]).ok


@pytest.mark.parametrize(
    "name,user_allergen",
    [("Peanut Chikki", "tree_nut"), ("Grilled Chicken Bowl", "egg"), ("Veg Thali", "fish"),
     ("Shellfish-free Thali", "sesame")],
)
def test_no_false_positive_on_partial_words(name, user_allergen):
    assert check_dish(dish(name=name, veg_type="nonveg"), "nonveg", [user_allergen]).ok


# ---------------------------------------------------------------- whole dataset
def test_dataset_allergen_tags_always_block(dataset):
    for d in dataset.dishes:
        for a in d.allergens:
            assert not check_dish(facts(d), "nonveg", [a]).ok, (d.id, a)


def test_dataset_diet_rules(dataset):
    for d in dataset.dishes:
        f = facts(d)
        assert check_dish(f, "veg", []).ok == (d.veg_type == "veg")
        assert check_dish(f, "jain", []).ok == (d.veg_type == "veg" and d.jain_friendly)
        assert check_dish(f, "eggetarian", []).ok == (d.veg_type in ("veg", "egg"))
        assert check_dish(f, "nonveg", []).ok


def test_every_intent_profile_is_protected(dataset):
    """For all 40 intent profiles, no allowed dish violates the profile."""
    for intent in dataset.intents:
        diet = intent.profile.diet
        allergens = normalize_allergens(list(intent.profile.allergens))
        for d in dataset.dishes:
            if check_dish(facts(d), diet, allergens).ok:
                assert not set(allergens) & set(d.allergens), (intent.id, d.id)
                if diet in ("veg", "jain"):
                    assert d.veg_type == "veg", (intent.id, d.id)
                if diet == "jain":
                    assert d.jain_friendly, (intent.id, d.id)


def test_fish_allergy_blocks_every_fish_dish(dataset):
    fish = [d for d in dataset.dishes if "fish" in d.name.lower()]
    assert fish and all(d.allergens == [] or "shellfish" not in d.allergens for d in fish)
    assert all(not check_dish(facts(d), "nonveg", ["fish"]).ok for d in fish)
