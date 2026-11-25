from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.schemas.specifications import (
    EquipmentCategory,
    TypedSpecification,
    validate_category_specifications,
)


class EquipmentSeed(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sku: str = Field(min_length=1, max_length=64)
    category: EquipmentCategory
    equipment_type: str = Field(min_length=1, max_length=64)
    model_name: str = Field(min_length=1, max_length=128)
    vendor: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1)
    specifications: dict[str, TypedSpecification]

    @model_validator(mode="after")
    def check_category_fields(self):
        validate_category_specifications(self.category, self.specifications, self.equipment_type)
        return self


class EquipmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    sku: str
    category: EquipmentCategory
    equipment_type: str
    model_name: str
    vendor: str
    description: str
    specifications: dict[str, Any]
    embedding_model: str | None
    created_at: datetime


class EquipmentPage(BaseModel):
    items: list[EquipmentRead]
    total: int
    limit: int
    offset: int


class CatalogStats(BaseModel):
    total: int
    with_embeddings: int
    by_category: dict[str, int]
