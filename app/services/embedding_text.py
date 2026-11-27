import json
from collections.abc import Mapping
from typing import Any

from app.services.functional_search import functional_embedding_hint


def _get(item: Any, name: str) -> Any:
    if isinstance(item, Mapping):
        return item[name]
    return getattr(item, name)


def equipment_embedding_text(item: Any) -> str:
    """Create stable searchable text from a catalog row or seed record."""
    specifications = _get(item, "specifications")
    if not isinstance(specifications, Mapping):
        raise TypeError("Equipment specifications must be a mapping")

    spec_lines = []
    for name, raw in sorted(specifications.items()):
        if not isinstance(raw, Mapping) or "value" not in raw:
            raise ValueError(f"Invalid typed specification: {name}")
        unit = raw.get("unit")
        suffix = f" {unit}" if unit else ""
        spec_lines.append(f"{name}: {raw['value']}{suffix}")

    return "\n".join(
        (
            f"SKU: {_get(item, 'sku')}",
            f"Категория: {_get(item, 'category')}",
            f"Тип оборудования: {_get(item, 'equipment_type')}",
            f"Модель: {_get(item, 'model_name')}",
            f"Производитель: {_get(item, 'vendor')}",
            f"Описание: {_get(item, 'description')}",
            "Технические характеристики:",
            *spec_lines,
        )
    )


def tender_embedding_text(request: Any) -> str:
    """Include the tender wording and typed constraints in the search embedding."""
    lines = [f"Текст заявки: {request.query}"]
    if request.category is not None:
        lines.append(f"Категория: {request.category.value}")
    if request.equipment_type is not None:
        lines.append(f"Тип оборудования: {request.equipment_type}")
    for name, requirement in sorted(request.requirements.items()):
        value = json.dumps(requirement.value, ensure_ascii=False)
        if requirement.operator == "between":
            value = f"от {value} до {json.dumps(requirement.upper_value, ensure_ascii=False)}"
        else:
            value = f"{requirement.operator} {value}"
        unit = f" {requirement.unit}" if requirement.unit else ""
        lines.append(f"Требование {name}: {value}{unit}")
    intent_hint = functional_embedding_hint(request.query)
    if intent_hint is not None and request.category is None:
        lines.append(intent_hint)
    return "\n".join(lines)
