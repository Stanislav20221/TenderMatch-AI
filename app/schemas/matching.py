import math
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictBool,
    StrictFloat,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from app.schemas.equipment import EquipmentRead
from app.schemas.specifications import (
    CATEGORY_FIELDS,
    SENSOR_RANGE_UNITS,
    EquipmentCategory,
)
from app.services.functional_search import FunctionalCheck, FunctionalStatus
from app.schemas.units import normalize_unit_value

RequirementValue = StrictStr | StrictInt | StrictFloat | StrictBool


def _is_finite_number(value: int | float) -> bool:
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


class SpecificationRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["number", "integer", "text", "boolean"]
    unit: str | None
    operator: Literal["eq", "gte", "lte", "between"] = "eq"
    value: RequirementValue
    upper_value: RequirementValue | None = None

    @model_validator(mode="after")
    def validate_operator_values(self):
        numeric_types = {"number", "integer"}
        if self.operator != "eq" and self.type not in numeric_types:
            raise ValueError("Range operators require a numeric specification")
        if self.type == "number" and type(self.value) not in (int, float):
            raise ValueError("number requirements need a numeric value")
        if self.type == "number" and not _is_finite_number(self.value):
            raise ValueError("number requirements need a finite value")
        if self.type == "integer" and type(self.value) not in (int, float):
            raise ValueError("integer requirements need a numeric value")
        if self.type == "text" and type(self.value) is not str:
            raise ValueError("text requirements need a string value")
        if self.type == "boolean" and type(self.value) is not bool:
            raise ValueError("boolean requirements need a boolean value")
        if self.operator == "between":
            if self.upper_value is None:
                raise ValueError("between requirements need upper_value")
            if type(self.upper_value) not in (int, float):
                raise ValueError("between upper_value must be numeric")
            if not _is_finite_number(self.upper_value):
                raise ValueError("upper_value must be finite")
            if self.upper_value < self.value:
                raise ValueError("upper_value must be greater than or equal to value")
        elif self.upper_value is not None:
            raise ValueError("upper_value is only valid with the between operator")
        return self


class TenderMatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=4000)
    category: EquipmentCategory | None = None
    equipment_type: str | None = Field(default=None, min_length=1, max_length=64)
    requirements: dict[str, SpecificationRequirement] = Field(default_factory=dict)
    top_k: int = Field(default=5, ge=1, le=5)
    exact: bool = False

    @field_validator("query")
    @classmethod
    def strip_query(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("query must not be blank")
        return value

    @model_validator(mode="before")
    @classmethod
    def normalize_requirement_units(cls, raw):
        if not isinstance(raw, dict) or not isinstance(raw.get("requirements"), dict):
            return raw
        try:
            category = EquipmentCategory(raw.get("category"))
        except (ValueError, TypeError):
            return raw
        expected = CATEGORY_FIELDS[category].copy()
        equipment_type = raw.get("equipment_type")
        if category is EquipmentCategory.SENSOR and equipment_type in SENSOR_RANGE_UNITS:
            unit, _ = SENSOR_RANGE_UNITS[equipment_type]
            expected["range_min"] = ("number", unit)
            expected["range_max"] = ("number", unit)

        requirements = raw["requirements"]
        for name, requirement in requirements.items():
            if not isinstance(requirement, dict) or name not in expected:
                continue
            expected_type, target_unit = expected[name]
            source_unit = requirement.get("unit")
            if target_unit is None or not isinstance(source_unit, str):
                continue
            for field_name in ("value", "upper_value"):
                value = requirement.get(field_name)
                if expected_type not in {"number", "integer"} or type(value) not in (int, float):
                    continue
                converted = normalize_unit_value(value, source_unit, target_unit)
                if converted is not None:
                    requirement[field_name] = converted
                    requirement["unit"] = target_unit
        return raw

    @model_validator(mode="after")
    def validate_tender_requirements(self):
        if (self.equipment_type is not None or self.requirements) and self.category is None:
            raise ValueError("category is required when equipment_type or requirements are specified")
        if self.category is None:
            return self

        expected = CATEGORY_FIELDS[self.category].copy()
        if self.category is EquipmentCategory.SENSOR:
            if self.equipment_type is not None and self.equipment_type not in SENSOR_RANGE_UNITS:
                raise ValueError(f"Unsupported sensor type: {self.equipment_type}")
            range_requirements = {"range_min", "range_max"} & self.requirements.keys()
            if range_requirements and self.equipment_type is None:
                raise ValueError("equipment_type is required for sensor range requirements")
            if self.equipment_type is not None:
                unit, _ = SENSOR_RANGE_UNITS[self.equipment_type]
                expected["range_min"] = ("number", unit)
                expected["range_max"] = ("number", unit)

        for name, requirement in self.requirements.items():
            if name not in expected:
                raise ValueError(f"Unknown {self.category.value} specification: {name}")
            expected_type, expected_unit = expected[name]
            if requirement.type != expected_type or requirement.unit != expected_unit:
                raise ValueError(
                    f"{self.category.value}.{name} expects type={expected_type!r}, unit={expected_unit!r}"
                )
        return self


class MatchItem(BaseModel):
    equipment: EquipmentRead
    similarity: float
    compatibility_status: Literal["confirmed", "unknown", "not_specified"]
    compatible: bool | None
    matched_requirements: list[str]
    unknown_requirements: list[str]
    pump_working_point_verified: bool | None = None
    technical_note: str | None = None
    functional_status: FunctionalStatus = "not_assessed"
    functional_checks: list[FunctionalCheck] = Field(default_factory=list)


class FunctionalIntentSummary(BaseModel):
    kind: str
    category: EquipmentCategory
    label: str
    applied_as_category_filter: bool = False


class TenderMatchResponse(BaseModel):
    query: str
    embedding_model: str
    top_k: int
    count: int
    eligible_count: int
    embedded_eligible_count: int
    unknown_candidate_count: int
    items: list[MatchItem]
    unknown_items: list[MatchItem]
    functional_intent: FunctionalIntentSummary | None = None
    review_items: list[MatchItem] = Field(default_factory=list)
    excluded_items: list[MatchItem] = Field(default_factory=list)
    excluded_count: int = 0
