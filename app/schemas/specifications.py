from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictFloat, StrictInt, StrictStr


class EquipmentCategory(StrEnum):
    PUMP = "pump"
    VALVE = "valve"
    FLOW_METER = "flow_meter"
    SENSOR = "sensor"
    CONTROL_CABINET = "control_cabinet"


# Equipment types are currently represented as strings in the catalog. Keep the
# accepted values in one place so API classifiers and catalog generation agree.
EQUIPMENT_TYPES_BY_CATEGORY: dict[EquipmentCategory, tuple[str, ...]] = {
    EquipmentCategory.PUMP: ("centrifugal", "submersible", "drainage", "booster"),
    EquipmentCategory.VALVE: ("gate", "ball", "butterfly", "check"),
    EquipmentCategory.FLOW_METER: ("electromagnetic", "ultrasonic", "vortex", "turbine"),
    EquipmentCategory.SENSOR: ("pressure", "level", "temperature", "moisture"),
    EquipmentCategory.CONTROL_CABINET: (
        "pump_control", "booster_control", "lift_station", "telemetry"
    ),
}


def equipment_type_is_valid(category: EquipmentCategory, equipment_type: str | None) -> bool:
    return equipment_type is None or equipment_type in EQUIPMENT_TYPES_BY_CATEGORY[category]


class TypedSpecification(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: StrictStr | StrictInt | StrictFloat | StrictBool
    type: Literal["number", "integer", "text", "boolean"]
    unit: str | None


# Each quantity has one declared dimension, preventing comparisons across unlike units.
CATEGORY_FIELDS: dict[EquipmentCategory, dict[str, tuple[str, str | None]]] = {
    EquipmentCategory.PUMP: {
        "flow": ("number", "m3/h"),
        "head": ("number", "m"),
        "voltage": ("number", "V"),
        "purpose": ("text", None),
        "medium": ("text", None),
    },
    EquipmentCategory.VALVE: {
        "nominal_diameter": ("integer", "mm"),
        "pressure_class": ("number", "bar"),
        "body_material": ("text", None),
        "valve_design": ("text", None),
        "connection": ("text", None),
    },
    EquipmentCategory.FLOW_METER: {
        "measuring_range": ("number", "m3/h"),
        "nominal_diameter": ("integer", "mm"),
        "accuracy": ("number", "%"),
        "medium": ("text", None),
        "output_signal": ("text", None),
    },
    EquipmentCategory.SENSOR: {
        "measured_parameter": ("text", None),
        # The range unit is selected and checked by sensor subtype below.
        "range_min": ("number", None),
        "range_max": ("number", None),
        "supply_voltage": ("number", "V"),
        "output_signal": ("text", None),
        "ip_rating": ("text", None),
    },
    EquipmentCategory.CONTROL_CABINET: {
        "rated_voltage": ("number", "V"),
        "rated_current": ("number", "A"),
        "motor_count": ("integer", "units"),
        "protection_rating": ("text", None),
        "control_mode": ("text", None),
    },
}


SENSOR_RANGE_UNITS = {
    "pressure": ("bar", "pressure"),
    "level": ("m", "water level"),
    "temperature": ("°C", "temperature"),
    "moisture": ("%", "moisture"),
}


def validate_category_specifications(
    category: EquipmentCategory | str, raw: dict, equipment_type: str | None = None
) -> dict:
    category = EquipmentCategory(category)
    expected = CATEGORY_FIELDS[category].copy()
    if category is EquipmentCategory.SENSOR and equipment_type is not None:
        if equipment_type not in SENSOR_RANGE_UNITS:
            raise ValueError(f"Unsupported sensor type: {equipment_type}")
        unit, measured_parameter = SENSOR_RANGE_UNITS[equipment_type]
        expected["range_min"] = ("number", unit)
        expected["range_max"] = ("number", unit)
        measured_spec = raw.get("measured_parameter")
        actual_parameter = (
            measured_spec.value
            if isinstance(measured_spec, TypedSpecification)
            else measured_spec.get("value") if isinstance(measured_spec, dict) else None
        )
        if actual_parameter != measured_parameter:
            raise ValueError(
                f"sensor type {equipment_type!r} expects measured_parameter={measured_parameter!r}"
            )
    if set(raw) != set(expected):
        missing = sorted(set(expected) - set(raw))
        extra = sorted(set(raw) - set(expected))
        raise ValueError(f"specification keys mismatch; missing={missing}, extra={extra}")

    validated: dict[str, dict] = {}
    for name, (expected_type, expected_unit) in expected.items():
        spec = TypedSpecification.model_validate(raw[name])
        if spec.type != expected_type or spec.unit != expected_unit:
            raise ValueError(
                f"{category.value}.{name} expects type={expected_type!r}, unit={expected_unit!r}"
            )
        value = spec.value
        valid_value = (
            (expected_type == "number" and type(value) in (int, float))
            or (expected_type == "integer" and type(value) is int)
            or (expected_type == "text" and type(value) is str)
            or (expected_type == "boolean" and type(value) is bool)
        )
        if not valid_value:
            raise ValueError(f"{category.value}.{name} has a value incompatible with {expected_type}")
        validated[name] = spec.model_dump()
    return validated
