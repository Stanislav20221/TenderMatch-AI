import json
import random
from pathlib import Path
from typing import Any

from sqlalchemy import case, or_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.schemas.equipment import EquipmentSeed
from app.schemas.specifications import EquipmentCategory

CATALOG_SIZE_PER_CATEGORY = 16
DEFAULT_SEED = 2025


def _typed(value: Any, kind: str, unit: str | None) -> dict[str, Any]:
    return {"value": value, "type": kind, "unit": unit}


def generate_catalog(seed: int = DEFAULT_SEED) -> list[dict[str, Any]]:
    rng = random.Random(seed)
    generated: list[dict[str, Any]] = []
    category_data = [
        (EquipmentCategory.PUMP, "PMP", ["centrifugal", "submersible", "drainage", "booster"]),
        (EquipmentCategory.VALVE, "VLV", ["gate", "ball", "butterfly", "check"]),
        (EquipmentCategory.FLOW_METER, "FLM", ["electromagnetic", "ultrasonic", "vortex", "turbine"]),
        (EquipmentCategory.SENSOR, "SNS", ["pressure", "level", "temperature", "moisture"]),
        (EquipmentCategory.CONTROL_CABINET, "CAB", ["pump_control", "booster_control", "lift_station", "telemetry"]),
    ]
    for category, prefix, types in category_data:
        for index in range(1, CATALOG_SIZE_PER_CATEGORY + 1):
            kind = types[(index - 1) % len(types)]
            if category is EquipmentCategory.PUMP:
                specs = {
                    "flow": _typed(round(5 + index * 1.7, 1), "number", "m3/h"),
                    "head": _typed(round(10 + index * 2.3, 1), "number", "m"),
                    "voltage": _typed(rng.choice([230, 400]), "number", "V"),
                    "purpose": _typed(rng.choice(["water supply", "drainage", "circulation"]), "text", None),
                    "medium": _typed(rng.choice(["clean water", "wastewater", "process water"]), "text", None),
                }
            elif category is EquipmentCategory.VALVE:
                specs = {
                    "nominal_diameter": _typed(rng.choice([25, 40, 50, 80, 100, 150, 200]), "integer", "mm"),
                    "pressure_class": _typed(float(rng.choice([6, 10, 16, 25])), "number", "bar"),
                    "body_material": _typed(rng.choice(["ductile iron", "stainless steel", "bronze"]), "text", None),
                    "valve_design": _typed(kind, "text", None),
                    "connection": _typed(rng.choice(["flanged", "threaded", "grooved"]), "text", None),
                }
            elif category is EquipmentCategory.FLOW_METER:
                specs = {
                    "measuring_range": _typed(round(10 + index * 2.1, 1), "number", "m3/h"),
                    "nominal_diameter": _typed(rng.choice([25, 40, 50, 80, 100, 150, 200]), "integer", "mm"),
                    "accuracy": _typed(float(rng.choice([0.5, 1.0, 1.5])), "number", "%"),
                    "medium": _typed(rng.choice(["clean water", "wastewater", "process water"]), "text", None),
                    "output_signal": _typed(rng.choice(["4-20 mA", "pulse", "Modbus RTU"]), "text", None),
                }
            elif category is EquipmentCategory.SENSOR:
                range_unit, measured = {
                    "pressure": ("bar", "pressure"),
                    "level": ("m", "water level"),
                    "temperature": ("°C", "temperature"),
                    "moisture": ("%", "moisture"),
                }[kind]
                range_min, range_max = {
                    "pressure": (0.0, float(rng.choice([6, 10, 16, 25]))),
                    "level": (0.0, float(rng.choice([4, 6, 10, 15]))),
                    "temperature": (-20.0, float(rng.choice([80, 100, 120]))),
                    "moisture": (0.0, 100.0),
                }[kind]
                specs = {
                    "measured_parameter": _typed(measured, "text", None),
                    "range_min": _typed(range_min, "number", range_unit),
                    "range_max": _typed(range_max, "number", range_unit),
                    "supply_voltage": _typed(float(rng.choice([12, 24, 230])), "number", "V"),
                    "output_signal": _typed(rng.choice(["4-20 mA", "0-10 V", "dry contact"]), "text", None),
                    "ip_rating": _typed(rng.choice(["IP54", "IP65", "IP67"]), "text", None),
                }
            else:
                specs = {
                    "rated_voltage": _typed(float(rng.choice([230, 400])), "number", "V"),
                    "rated_current": _typed(float(rng.choice([16, 25, 40, 63])), "number", "A"),
                    "motor_count": _typed(rng.choice([1, 2, 3, 4]), "integer", "units"),
                    "protection_rating": _typed(rng.choice(["IP31", "IP54", "IP65"]), "text", None),
                    "control_mode": _typed(rng.choice(["manual", "automatic", "automatic with telemetry"]), "text", None),
                }
            item = {
                "sku": f"TM-{prefix}-{index:03d}",
                "category": category.value,
                "equipment_type": kind,
                "model_name": f"TM-{prefix}-MODEL-{index:03d}",
                "vendor": "TenderMatch Demo Works (fictional)",
                "description": (
                    f"Вымышленная демонстрационная позиция {category.value}: {kind}. "
                    "Параметры предназначены только для тестирования каталога; паспорт и реальные ссылки отсутствуют."
                ),
                "specifications": specs,
            }
            EquipmentSeed.model_validate(item)
            generated.append(item)
    return generated


def validate_catalog(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    validated = [EquipmentSeed.model_validate(record).model_dump(mode="json") for record in records]
    skus = [record["sku"] for record in validated]
    if len(skus) != len(set(skus)):
        raise ValueError("Catalog contains duplicate SKU values")
    expected_counts = {category.value: CATALOG_SIZE_PER_CATEGORY for category in EquipmentCategory}
    actual_counts = {category: 0 for category in expected_counts}
    for record in validated:
        actual_counts[record["category"]] += 1
    if len(validated) != CATALOG_SIZE_PER_CATEGORY * len(EquipmentCategory) or actual_counts != expected_counts:
        raise ValueError(f"Catalog must contain {expected_counts}; received {actual_counts}")
    return validated


def write_catalog(path: Path, seed: int = DEFAULT_SEED) -> int:
    catalog = validate_catalog(generate_catalog(seed))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return len(catalog)


def load_catalog_records(session: Session, records: list[dict[str, Any]]) -> int:
    # Keep deterministic catalog generation usable without a live DB driver.
    from app.models import Equipment

    catalog = validate_catalog(records)
    rows = [{**record, "embedding": None, "embedding_model": None} for record in catalog]
    statement = insert(Equipment).values(rows)
    content_changed = or_(
        Equipment.category.is_distinct_from(statement.excluded.category),
        Equipment.equipment_type.is_distinct_from(statement.excluded.equipment_type),
        Equipment.model_name.is_distinct_from(statement.excluded.model_name),
        Equipment.vendor.is_distinct_from(statement.excluded.vendor),
        Equipment.description.is_distinct_from(statement.excluded.description),
        Equipment.specifications.is_distinct_from(statement.excluded.specifications),
    )
    statement = statement.on_conflict_do_update(
        constraint="uq_equipment_sku",
        set_={
            "category": statement.excluded.category,
            "equipment_type": statement.excluded.equipment_type,
            "model_name": statement.excluded.model_name,
            "vendor": statement.excluded.vendor,
            "description": statement.excluded.description,
            "specifications": statement.excluded.specifications,
            "embedding": case((content_changed, None), else_=Equipment.embedding),
            "embedding_model": case((content_changed, None), else_=Equipment.embedding_model),
        },
    )
    session.execute(statement)
    return len(catalog)


def load_catalog_file(session: Session, path: Path) -> int:
    records = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        raise ValueError("Catalog JSON root must be an array")
    return load_catalog_records(session, records)
