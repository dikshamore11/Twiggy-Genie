from __future__ import annotations

from datetime import time

import pytest

from app.dataset.parsing import is_within_hours, parse_open_hours, split_dish_name


@pytest.mark.parametrize(
    "name,expected",
    [
        ("Mysore Masala Dosa", ("Mysore Masala Dosa", None)),
        ("Masala Dosa (Regular)", ("Masala Dosa", "Regular")),
        ("Fish Fry (Coastal) (Combo)", ("Fish Fry", "Coastal, Combo")),
        ("Prawn Curry (Coastal)", ("Prawn Curry", "Coastal")),
    ],
)
def test_split_dish_name(name, expected):
    assert split_dish_name(name) == expected


def test_every_dataset_name_splits(dataset):
    for d in dataset.dishes:
        base, _ = split_dish_name(d.name)
        assert base and "(" not in base, d.name


def test_parse_open_hours():
    assert parse_open_hours("10:00-23:00") == (time(10), time(23), False)
    assert parse_open_hours("18:00-02:00") == (time(18), time(2), True)


@pytest.mark.parametrize(
    "now,expected",
    [(time(17, 59), False), (time(18), True), (time(23, 30), True), (time(1, 59), True), (time(2), False)],
)
def test_overnight_window(now, expected):
    assert is_within_hours(now, time(18), time(2)) is expected


def test_day_window():
    assert is_within_hours(time(10), time(10), time(23))
    assert not is_within_hours(time(23), time(10), time(23))
