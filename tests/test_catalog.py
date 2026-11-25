from collections import Counter

import pytest

from app.schemas.specifications import EquipmentCategory, validate_category_specifications
from app.services.catalog import generate_catalog, validate_catalog


def test_catalog_has_eighty_deterministic_records() -> None:
    first = generate_catalog(seed=123)
    second = generate_catalog(seed=123)
    assert first == second
    assert len(first) == 80
    assert Counter(row["category"] for row in first) == {
        category.value: 16 for category in EquipmentCategory
    }
    assert len({row["sku"] for row in first}) == 80


def test_catalog_validation_rejects_duplicate_skus() -> None:
    rows = generate_catalog()
    rows[1]["sku"] = rows[0]["sku"]
    with pytest.raises(ValueError, match="duplicate SKU"):
        validate_catalog(rows)


def test_pump_units_are_typed_and_locked_to_expected_dimensions() -> None:
    pump = generate_catalog()[0]["specifications"]
    validated = validate_category_specifications(EquipmentCategory.PUMP, pump)
    assert validated["flow"] == {"value": pump["flow"]["value"], "type": "number", "unit": "m3/h"}
    pump["head"]["unit"] = "bar"
    with pytest.raises(ValueError, match="expects type"):
        validate_category_specifications("pump", pump)


def test_descriptions_are_explicitly_synthetic_and_have_no_fake_passport_links() -> None:
    rows = generate_catalog()
    assert all("Вымышленная" in row["description"] for row in rows)
    assert all("http://" not in row["description"] and "https://" not in row["description"] for row in rows)


def test_sensor_ranges_keep_subtype_units_separate() -> None:
    sensors = [row for row in generate_catalog() if row["category"] == "sensor"]
    units_by_type = {
        row["equipment_type"]: row["specifications"]["range_max"]["unit"] for row in sensors
    }
    assert units_by_type == {"pressure": "bar", "level": "m", "temperature": "°C", "moisture": "%"}
