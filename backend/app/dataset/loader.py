"""Load, validate and inspect the dataset. Read-only: never writes to DATASET_DIR."""

from __future__ import annotations

import csv
import json
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from app.dataset.schemas import RawDish, RawIntent, RawRestaurant

RESTAURANTS_JSON = "restaurants.json"
DISHES_JSON = "dishes.json"
INTENTS_JSON = "intents.json"
RESTAURANTS_CSV = "restaurants.csv"
DISHES_CSV = "dishes.csv"


class DatasetError(ValueError):
    pass


@dataclass
class Dataset:
    restaurants: list[RawRestaurant]
    dishes: list[RawDish]
    intents: list[RawIntent]


@dataclass
class InspectionReport:
    counts: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    facts: dict[str, object] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.errors


def _read_json(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, list):
        raise DatasetError(f"{path.name}: expected a JSON array")
    return data


def load_dataset(dataset_dir: Path) -> Dataset:
    """Parse and strictly validate the JSON files. Raises DatasetError on any problem."""
    if not dataset_dir.is_dir():
        raise DatasetError(f"dataset dir not found: {dataset_dir}")
    errors: list[str] = []

    def parse(model, rows: list[dict], label: str):
        out = []
        for i, row in enumerate(rows):
            try:
                out.append(model.model_validate(row))
            except Exception as e:  # pydantic ValidationError
                errors.append(f"{label}[{i}] id={row.get('id')!r}: {e}")
        return out

    restaurants = parse(RawRestaurant, _read_json(dataset_dir / RESTAURANTS_JSON), "restaurants")
    dishes = parse(RawDish, _read_json(dataset_dir / DISHES_JSON), "dishes")
    intents = parse(RawIntent, _read_json(dataset_dir / INTENTS_JSON), "intents")

    r_ids = [r.id for r in restaurants]
    d_ids = [d.id for d in dishes]
    for label, ids in (("restaurant", r_ids), ("dish", d_ids)):
        dups = [k for k, c in Counter(ids).items() if c > 1]
        if dups:
            errors.append(f"duplicate {label} ids: {dups[:10]}")
    known = set(r_ids)
    orphans = [d.id for d in dishes if d.restaurant_id not in known]
    if orphans:
        errors.append(f"dishes with unknown restaurant_id: {orphans[:10]}")

    if errors:
        raise DatasetError("dataset validation failed:\n" + "\n".join(errors[:50]))
    return Dataset(restaurants=restaurants, dishes=dishes, intents=intents)


def _csv_matches_json(ds: Dataset, dataset_dir: Path, report: InspectionReport) -> None:
    """Cross-check the CSV copies against the JSON (the JSON is the seed source)."""

    def b(s: str) -> bool:
        return s.strip().lower() == "true"

    try:
        with (dataset_dir / RESTAURANTS_CSV).open(encoding="utf-8", newline="") as f:
            rcsv = {row["id"]: row for row in csv.DictReader(f)}
        with (dataset_dir / DISHES_CSV).open(encoding="utf-8", newline="") as f:
            dcsv = {row["id"]: row for row in csv.DictReader(f)}
    except FileNotFoundError as e:
        report.warnings.append(f"CSV cross-check skipped: {e}")
        return

    mismatches: list[str] = []
    for r in ds.restaurants:
        c = rcsv.get(r.id)
        if c is None:
            mismatches.append(f"{r.id} missing from CSV")
            continue
        if (c["name"], c["city"], c["cuisine"], c["description"], c["open_hours"]) != (
            r.name, r.city, r.cuisine, r.description, r.open_hours
        ) or b(c["is_open"]) != r.is_open or int(c["price_band"]) != r.price_band \
                or abs(float(c["lat"]) - r.lat) > 1e-9 or abs(float(c["lng"]) - r.lng) > 1e-9 \
                or abs(float(c["rating"]) - r.rating) > 1e-9:
            mismatches.append(r.id)
    for d in ds.dishes:
        c = dcsv.get(d.id)
        if c is None:
            mismatches.append(f"{d.id} missing from CSV")
            continue
        allergens = [a for a in c["allergens"].split(";") if a]
        if (c["restaurant_id"], c["name"], c["veg_type"]) != (d.restaurant_id, d.name, d.veg_type) \
                or b(c["jain_friendly"]) != d.jain_friendly or int(c["spice_level"]) != d.spice_level \
                or sorted(allergens) != sorted(d.allergens) or int(c["price"]) != d.price \
                or int(c["prep_minutes"]) != d.prep_minutes or abs(float(c["rating"]) - d.rating) > 1e-9:
            mismatches.append(d.id)
    extra = (set(rcsv) - {r.id for r in ds.restaurants}) | (set(dcsv) - {d.id for d in ds.dishes})
    mismatches += [f"{x} only in CSV" for x in sorted(extra)]
    report.facts["csv_json_mismatches"] = len(mismatches)
    if mismatches:
        report.warnings.append(f"CSV differs from JSON for {len(mismatches)} rows: {mismatches[:10]}")


def inspect_dataset(dataset_dir: Path) -> InspectionReport:
    from app.services.safety.injection import scan_text  # local import: keep loader pure

    report = InspectionReport()
    try:
        ds = load_dataset(dataset_dir)
    except DatasetError as e:
        report.errors.append(str(e))
        return report

    report.counts = {
        "restaurants": len(ds.restaurants),
        "dishes": len(ds.dishes),
        "intents": len(ds.intents),
    }
    per_rest = Counter(d.restaurant_id for d in ds.dishes)
    report.facts["dishes_per_restaurant"] = dict(Counter(per_rest.values()))
    report.facts["cities"] = dict(Counter(r.city for r in ds.restaurants))
    report.facts["cuisines"] = dict(Counter(r.cuisine for r in ds.restaurants))
    report.facts["closed_restaurants"] = [r.id for r in ds.restaurants if not r.is_open]
    report.facts["open_hours"] = dict(Counter(r.open_hours for r in ds.restaurants))
    report.facts["veg_type"] = dict(Counter(d.veg_type for d in ds.dishes))
    report.facts["spice_level"] = dict(sorted(Counter(d.spice_level for d in ds.dishes).items()))
    report.facts["allergens"] = dict(Counter(a for d in ds.dishes for a in d.allergens))
    report.facts["jain_friendly_true"] = sum(d.jain_friendly for d in ds.dishes)
    report.facts["price_range"] = (min(d.price for d in ds.dishes), max(d.price for d in ds.dishes))
    report.facts["prep_minutes_range"] = (
        min(d.prep_minutes for d in ds.dishes), max(d.prep_minutes for d in ds.dishes)
    )
    report.facts["injection_flagged"] = sorted(
        r.id for r in ds.restaurants if scan_text(r.description).flagged
    )

    # Documented-vs-actual discrepancies (warnings, not errors).
    zero_spice = sum(1 for d in ds.dishes if d.spice_level == 0)
    if zero_spice:
        report.warnings.append(f"{zero_spice} dishes have spice_level 0 (README documents 1-5)")
    bands = sorted({r.price_band for r in ds.restaurants})
    if bands != [1, 2, 3, 4]:
        report.warnings.append(f"price_band values present: {bands} (README documents 1-4)")
    bad_jain = [d.id for d in ds.dishes if d.jain_friendly and d.veg_type != "veg"]
    if bad_jain:
        report.warnings.append(f"jain_friendly dishes that are not veg: {bad_jain[:10]}")
    egg_no_allergen = [d.id for d in ds.dishes if d.veg_type == "egg" and "egg" not in d.allergens]
    if egg_no_allergen:
        report.warnings.append(f"egg-type dishes without egg allergen: {egg_no_allergen[:10]}")

    _csv_matches_json(ds, dataset_dir, report)
    return report
