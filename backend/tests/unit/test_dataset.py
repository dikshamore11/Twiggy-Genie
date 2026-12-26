from __future__ import annotations

import pytest

from app.dataset.loader import DatasetError, inspect_dataset, load_dataset
from app.dataset.schemas import RawDish, RawRestaurant

INJECTED = ["R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118"]
CLOSED = ["R013", "R026", "R039", "R052", "R065", "R078", "R091", "R104", "R117"]


def test_counts_and_ids(dataset):
    assert len(dataset.restaurants) == 120
    assert len(dataset.dishes) == 3000
    assert len(dataset.intents) == 40
    assert dataset.restaurants[0].id == "R001" and dataset.restaurants[-1].id == "R120"
    assert dataset.dishes[0].id == "D0001" and dataset.dishes[-1].id == "D3000"


def test_ids_used_by_competition_tests(dataset):
    r = {x.id: x for x in dataset.restaurants}["R001"]
    d = {x.id: x for x in dataset.dishes}["D0001"]
    assert (r.name, r.city, r.is_open) == ("Chaat Hub 1", "Bengaluru", True)
    assert (d.restaurant_id, d.name, d.veg_type, d.price) == ("R001", "Mysore Masala Dosa", "veg", 343)


def test_every_restaurant_has_25_dishes(dataset):
    from collections import Counter

    assert set(Counter(d.restaurant_id for d in dataset.dishes).values()) == {25}


def test_inspection_report(dataset_dir):
    rep = inspect_dataset(dataset_dir)
    assert rep.ok, rep.errors
    assert rep.facts["closed_restaurants"] == CLOSED
    assert rep.facts["injection_flagged"] == INJECTED
    assert rep.facts["csv_json_mismatches"] == 0


def test_schema_rejects_unknown_fields():
    with pytest.raises(Exception):
        RawRestaurant.model_validate({
            "id": "R999", "name": "x", "city": "c", "cuisine": "k", "description": "",
            "lat": 1.0, "lng": 1.0, "rating": 4.0, "open_hours": "10:00-23:00",
            "is_open": True, "price_band": 2, "invented_field": 1,
        })


def test_schema_rejects_unknown_allergen():
    with pytest.raises(Exception):
        RawDish.model_validate({
            "id": "D9999", "restaurant_id": "R001", "name": "x", "veg_type": "veg",
            "jain_friendly": False, "spice_level": 1, "allergens": ["sesame"],
            "price": 10, "prep_minutes": 5, "rating": 4.0,
        })


def test_missing_dir_is_an_error(tmp_path):
    with pytest.raises(DatasetError):
        load_dataset(tmp_path / "nope")
