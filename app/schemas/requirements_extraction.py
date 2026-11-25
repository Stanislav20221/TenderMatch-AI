from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictFloat, StrictInt, StrictStr, field_validator

from app.schemas.specifications import EquipmentCategory

ExtractedValue = StrictStr | StrictInt | StrictFloat
ExtractionOperator = Literal["eq", "gte", "lte", "between"]


class RequirementsExtractionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=4000)

    @field_validator("text")
    @classmethod
    def strip_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("text must not be blank")
        return value


class ExtractedLabel(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: str
    confidence: float = Field(ge=0, le=1)
    unambiguous: bool
    source_text: str


class ExtractedRequirement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    field: str
    type: Literal["number", "integer", "text"]
    value: ExtractedValue
    upper_value: ExtractedValue | None = None
    unit: str | None
    source_unit: str | None = None
    unit_compatible: bool = True
    operator: ExtractionOperator | None
    confidence: float = Field(ge=0, le=1)
    unambiguous: bool
    source_text: str
    clarification: str | None = None


class AmbiguousFragment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str
    reason: str


class RequirementsExtractionResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str
    category: EquipmentCategory | None = None
    category_confidence: float = Field(default=0, ge=0, le=1)
    category_unambiguous: bool = False
    equipment_type: str | None = None
    equipment_type_confidence: float = Field(default=0, ge=0, le=1)
    equipment_type_unambiguous: bool = False
    requirements: list[ExtractedRequirement] = Field(default_factory=list)
    ambiguous_fragments: list[AmbiguousFragment] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
