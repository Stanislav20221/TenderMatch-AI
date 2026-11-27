from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictStr, model_validator

from app.schemas.requirements_extraction import RequirementsExtractionResponse
from app.schemas.specifications import (
    EQUIPMENT_TYPES_BY_CATEGORY,
    EquipmentCategory,
    equipment_type_is_valid,
)


class ClassificationMode(StrEnum):
    RULES = "rules"
    LLM = "llm"
    HYBRID = "hybrid"


class ClassificationAnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)
    mode: ClassificationMode = ClassificationMode.RULES
    allow_paid_api_call: bool = False

    @model_validator(mode="after")
    def clean_text(self):
        self.text = self.text.strip()
        if not self.text:
            raise ValueError("text must not be blank")
        return self


class ClassificationLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: EquipmentCategory | None = None
    equipment_type: StrictStr | None = None
    ambiguous: StrictBool = False
    needs_review: StrictBool = False
    out_of_scope: StrictBool = False

    @model_validator(mode="after")
    def validate_category_type_pair(self):
        if self.category is None and self.equipment_type is not None:
            raise ValueError("equipment_type requires a category")
        if self.category is not None and not equipment_type_is_valid(self.category, self.equipment_type):
            raise ValueError("equipment_type is not valid for category")
        if self.category is None and not self.needs_review:
            raise ValueError("unclassified output must require review")
        if self.category is not None and self.equipment_type is None and not self.needs_review:
            raise ValueError("unknown equipment type must require review")
        if self.ambiguous and not self.needs_review:
            raise ValueError("ambiguous classification must require review")
        if self.out_of_scope and (self.category is not None or self.equipment_type is not None or not self.needs_review):
            raise ValueError("out-of-scope output must have null labels and require review")
        return self


class ClassificationMethodResult(ClassificationLabel):
    source: Literal["rules", "llm"]


class ClassificationConflict(BaseModel):
    field: Literal["category", "equipment_type"]
    rules_value: str | None
    llm_value: str | None


class ClassificationAnalyzeResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    mode: ClassificationMode
    category: EquipmentCategory | None
    equipment_type: str | None
    source: Literal["rules", "llm", "agreement", "unresolved"]
    rule_result: ClassificationMethodResult | None = None
    llm_result: ClassificationMethodResult | None = None
    conflicts: list[ClassificationConflict] = Field(default_factory=list)
    ambiguous: bool = False
    needs_review: bool = False
    out_of_scope: bool = False
    technical_parameters: RequirementsExtractionResponse
    warnings: list[str] = Field(default_factory=list)
    model: str | None = None
    prompt_version: str | None = None

    @model_validator(mode="after")
    def validate_result_pair(self):
        if self.category is None and self.equipment_type is not None:
            raise ValueError("equipment_type requires a category")
        if self.category is not None and not equipment_type_is_valid(self.category, self.equipment_type):
            raise ValueError("equipment_type is not valid for category")
        return self


def valid_types_for_category(category: EquipmentCategory) -> tuple[str, ...]:
    return EQUIPMENT_TYPES_BY_CATEGORY[category]
