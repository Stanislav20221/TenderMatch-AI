from dataclasses import dataclass
from math import isfinite
from typing import Literal

from app.schemas.matching import SpecificationRequirement


@dataclass(frozen=True)
class CompatibilityResult:
    status: Literal["confirmed", "unknown", "incompatible", "not_specified"]
    matched_requirements: tuple[str, ...]
    unknown_requirements: tuple[str, ...]
    incompatible_requirements: tuple[str, ...]


def _valid_value(kind: str, value: object) -> bool:
    if kind == "number":
        return type(value) in (int, float) and isfinite(value)
    if kind == "integer":
        return type(value) is int
    if kind == "text":
        return type(value) is str
    if kind == "boolean":
        return type(value) is bool
    return False


def _satisfies(actual: int | float | str | bool, requirement: SpecificationRequirement) -> bool:
    expected = requirement.value
    if requirement.operator == "eq":
        return actual == expected
    if requirement.operator == "gte":
        return actual >= expected
    if requirement.operator == "lte":
        return actual <= expected
    return requirement.value <= actual <= requirement.upper_value


def classify_compatibility(
    specifications: dict[str, object], requirements: dict[str, SpecificationRequirement]
) -> CompatibilityResult:
    if not requirements:
        return CompatibilityResult("not_specified", (), (), ())

    matched: list[str] = []
    unknown: list[str] = []
    incompatible: list[str] = []

    for name, requirement in requirements.items():
        raw = specifications.get(name)
        if not isinstance(raw, dict) or "value" not in raw or raw["value"] is None:
            unknown.append(name)
            continue
        if raw.get("type") != requirement.type or raw.get("unit") != requirement.unit:
            unknown.append(name)
            continue
        actual = raw["value"]
        if not _valid_value(requirement.type, actual):
            unknown.append(name)
            continue
        if _satisfies(actual, requirement):
            matched.append(name)
        else:
            incompatible.append(name)

    if incompatible:
        status: Literal["confirmed", "unknown", "incompatible", "not_specified"] = "incompatible"
    elif unknown:
        status = "unknown"
    else:
        status = "confirmed"
    return CompatibilityResult(status, tuple(matched), tuple(unknown), tuple(incompatible))
