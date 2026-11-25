"""Conservative, deterministic extraction of catalog-backed tender requirements."""

from __future__ import annotations

import re
from dataclasses import dataclass
from math import isfinite

from pydantic import ValidationError

from app.schemas.matching import SpecificationRequirement, TenderMatchRequest
from app.schemas.requirements_extraction import (
    AmbiguousFragment,
    ExtractedLabel,
    ExtractedRequirement,
    RequirementsExtractionRequest,
    RequirementsExtractionResponse,
)
from app.schemas.specifications import CATEGORY_FIELDS, SENSOR_RANGE_UNITS, EquipmentCategory
from app.schemas.units import normalize_unit_value


@dataclass(frozen=True)
class _TypeRule:
    value: str
    pattern: re.Pattern[str]


@dataclass(frozen=True)
class _FieldRule:
    key: str
    aliases: tuple[re.Pattern[str], ...]


@dataclass(frozen=True)
class _Unit:
    dimension: str
    canonical: str


def _patterns(*values: str) -> tuple[re.Pattern[str], ...]:
    return tuple(re.compile(value, re.IGNORECASE) for value in values)


_CATEGORY_RULES: dict[EquipmentCategory, tuple[re.Pattern[str], ...]] = {
    EquipmentCategory.PUMP: _patterns(r"\bнасос\w*"),
    EquipmentCategory.VALVE: _patterns(
        r"\bарматур\w*", r"\bзадвижк\w*", r"\bклапан\w*", r"\bкран\w*", r"\bзатвор\w*"
    ),
    EquipmentCategory.FLOW_METER: _patterns(r"\bрасходомер\w*", r"\bсч[её]тчик\w*\s+расхода"),
    EquipmentCategory.SENSOR: _patterns(r"\bдатчик\w*"),
    EquipmentCategory.CONTROL_CABINET: _patterns(r"\bшкаф\w*\s+(?:управлен\w*|автомат\w*)"),
}

_TYPE_RULES: dict[EquipmentCategory, tuple[_TypeRule, ...]] = {
    EquipmentCategory.PUMP: (
        _TypeRule("centrifugal", re.compile(r"\bцентробежн\w*", re.IGNORECASE)),
        _TypeRule("submersible", re.compile(r"\bпогружн\w*", re.IGNORECASE)),
        _TypeRule("drainage", re.compile(r"\bдренажн\w*", re.IGNORECASE)),
        _TypeRule(r"booster", re.compile(r"\bповышен\w*\s+давлен\w*|\bповысительн\w*", re.IGNORECASE)),
    ),
    EquipmentCategory.VALVE: (
        _TypeRule("gate", re.compile(r"\bзадвижк\w*", re.IGNORECASE)),
        _TypeRule("ball", re.compile(r"\bшаров\w*\s+кран\w*", re.IGNORECASE)),
        _TypeRule("butterfly", re.compile(r"\bдисков\w*\s+затвор\w*", re.IGNORECASE)),
        _TypeRule("check", re.compile(r"\bобратн\w*\s+клапан\w*", re.IGNORECASE)),
    ),
    EquipmentCategory.FLOW_METER: (
        _TypeRule("electromagnetic", re.compile(r"\bэлектромагнитн\w*", re.IGNORECASE)),
        _TypeRule("ultrasonic", re.compile(r"\bультразвуков\w*", re.IGNORECASE)),
        _TypeRule("vortex", re.compile(r"\bвихрев\w*", re.IGNORECASE)),
        _TypeRule("turbine", re.compile(r"\bтурбинн\w*", re.IGNORECASE)),
    ),
    EquipmentCategory.SENSOR: (
        _TypeRule("pressure", re.compile(r"\bдавлен\w*", re.IGNORECASE)),
        _TypeRule("level", re.compile(r"\bуров\w*", re.IGNORECASE)),
        _TypeRule("temperature", re.compile(r"\bтемператур\w*", re.IGNORECASE)),
        _TypeRule("moisture", re.compile(r"\bвлажност\w*", re.IGNORECASE)),
    ),
    EquipmentCategory.CONTROL_CABINET: (
        _TypeRule("booster_control", re.compile(r"\bповышен\w*\s+давлен\w*", re.IGNORECASE)),
        _TypeRule("lift_station", re.compile(r"\bканализационн\w*\s+станц\w*|\bКНС\b", re.IGNORECASE)),
        _TypeRule("pump_control", re.compile(r"\bнасос\w*", re.IGNORECASE)),
        _TypeRule("telemetry", re.compile(r"\bтелеметр\w*", re.IGNORECASE)),
    ),
}

_FIELD_RULES: dict[EquipmentCategory, tuple[_FieldRule, ...]] = {
    EquipmentCategory.PUMP: (
        _FieldRule("flow", _patterns(r"\bрасход\w*", r"\bQ\b", r"\bпроизводительност\w*")),
        _FieldRule("head", _patterns(r"\bнапор\w*", r"\bH\b")),
        _FieldRule("voltage", _patterns(r"\bнапряжен\w*(?:\s+питан\w*)?", r"\bпитан\w*")),
    ),
    EquipmentCategory.VALVE: (
        _FieldRule("nominal_diameter", _patterns(r"\bноминальн\w*\s+диаметр\w*", r"\bдиаметр\w*", r"\bDN\b", r"\bДу\b")),
        _FieldRule("pressure_class", _patterns(r"\bкласс\w*\s+давлен\w*", r"\bрабоч\w*\s+давлен\w*", r"\bдавлен\w*")),
    ),
    EquipmentCategory.FLOW_METER: (
        _FieldRule("measuring_range", _patterns(r"\bдиапазон\w*\s+измерен\w*", r"\bизмеряем\w*\s+расход\w*", r"\bрасход\w*")),
        _FieldRule("nominal_diameter", _patterns(r"\bноминальн\w*\s+диаметр\w*", r"\bдиаметр\w*", r"\bDN\b", r"\bДу\b")),
        _FieldRule("accuracy", _patterns(r"\bпогрешност\w*", r"\bточност\w*")),
    ),
    EquipmentCategory.SENSOR: (
        _FieldRule("range_min", _patterns(r"\bнижн\w*\s+(?:предел\w*|границ\w*)", r"\bминимальн\w*\s+предел\w*")),
        _FieldRule("range_max", _patterns(r"\bверхн\w*\s+(?:предел\w*|границ\w*)", r"\bмаксимальн\w*\s+предел\w*")),
        _FieldRule("supply_voltage", _patterns(r"\bнапряжен\w*(?:\s+питан\w*)?", r"\bпитан\w*")),
    ),
    EquipmentCategory.CONTROL_CABINET: (
        _FieldRule("rated_voltage", _patterns(r"\bноминальн\w*\s+напряжен\w*", r"\bнапряжен\w*(?:\s+питан\w*)?")),
        _FieldRule("rated_current", _patterns(r"\bноминальн\w*\s+ток\w*", r"\bток\w*")),
        _FieldRule("motor_count", _patterns(r"\bколичеств\w*\s+двигател\w*", r"\bдвигател\w*")),
    ),
}

_NUMBER_RE = re.compile(r"(?<![\w])(?P<number>[+-]?\d+(?:[.,]\d+)?)(?![\w])")
_UNIT_RE = re.compile(
    r"\s*(?P<unit>"
    r"(?:м³|м3|m³|m3|м\^3|m\^3)\s*/\s*(?:час|ч|hour|h|сек|с|sec|s)|"
    r"(?:л|l)\s*/\s*(?:мин|min|с|sec|s)|"
    r"(?:кПа|kPa|мПа|MPa|Па|Pa|бар|bar)|"
    r"(?:кВ|kV|мВ|mV|В|V|вольт\w*)|"
    r"(?:мА|mA|кА|kA|А|A|ампер\w*)|"
    r"(?:мм|mm|см|cm|м|m|метр\w*)|"
    r"(?:°\s*[СC]|℃|°\s*[ФF]|°\s*[КK]|градус\w*)|"
    r"(?:%|процент\w*)|(?:шт\.?|единиц\w*)"
    r")(?![\w])",
    re.IGNORECASE,
)

_COMPARATOR_RE = re.compile(
    r"(?P<gte>>=|≥|не\s+менее(?:\s+чем)?|не\s+ниже|минимум|от)|"
    r"(?P<lte><=|≤|не\s+более(?:\s+чем)?|не\s+выше|максимум|до)|"
    r"(?P<eq>==|равно|равняется|составляет|=)",
    re.IGNORECASE,
)

_TEXT_RULES: dict[EquipmentCategory, dict[str, tuple[tuple[re.Pattern[str], str], ...]]] = {
    EquipmentCategory.PUMP: {
        "medium": (
            (re.compile(r"\bчист\w*\s+вод\w*", re.IGNORECASE), "clean water"),
            (re.compile(r"\bтехнологическ\w*\s+вод\w*", re.IGNORECASE), "process water"),
            (re.compile(r"\bсточн\w*\s+вод\w*", re.IGNORECASE), "wastewater"),
        ),
    },
    EquipmentCategory.FLOW_METER: {
        "medium": (
            (re.compile(r"\bчист\w*\s+вод\w*", re.IGNORECASE), "clean water"),
            (re.compile(r"\bтехнологическ\w*\s+вод\w*", re.IGNORECASE), "process water"),
            (re.compile(r"\bсточн\w*\s+вод\w*", re.IGNORECASE), "wastewater"),
        ),
        "output_signal": (
            (re.compile(r"\b4\s*[-–]\s*20\s*м?А\b", re.IGNORECASE), "4-20 mA"),
            (re.compile(r"\b0\s*[-–]\s*10\s*В\b", re.IGNORECASE), "0-10 V"),
            (re.compile(r"\bmodbus\s+rtu\b", re.IGNORECASE), "Modbus RTU"),
            (re.compile(r"\bсух\w*\s+контакт\w*", re.IGNORECASE), "dry contact"),
            (re.compile(r"\bимпульсн\w*\s+выход\w*", re.IGNORECASE), "pulse"),
        ),
    },
    EquipmentCategory.VALVE: {
        "body_material": (
            (re.compile(r"\bнержавеющ\w*\s+стал\w*", re.IGNORECASE), "stainless steel"),
            (re.compile(r"\bвысокопрочн\w*\s+чугун\w*", re.IGNORECASE), "ductile iron"),
            (re.compile(r"\bбронз\w*", re.IGNORECASE), "bronze"),
        ),
        "connection": (
            (re.compile(r"\bфланцев\w*\s+(?:присоединен\w*|подключен\w*)?", re.IGNORECASE), "flanged"),
            (re.compile(r"\bрезьбов\w*\s+(?:присоединен\w*|подключен\w*)?", re.IGNORECASE), "threaded"),
            (re.compile(r"\bканавочн\w*\s+(?:присоединен\w*|подключен\w*)?", re.IGNORECASE), "grooved"),
        ),
    },
    EquipmentCategory.SENSOR: {
        "ip_rating": ((re.compile(r"\bIP\s*(?:31|54|65)\b", re.IGNORECASE), ""),),
        "output_signal": (
            (re.compile(r"\b4\s*[-–]\s*20\s*м?А\b", re.IGNORECASE), "4-20 mA"),
            (re.compile(r"\b0\s*[-–]\s*10\s*В\b", re.IGNORECASE), "0-10 V"),
            (re.compile(r"\bmodbus\s+rtu\b", re.IGNORECASE), "Modbus RTU"),
            (re.compile(r"\bсух\w*\s+контакт\w*", re.IGNORECASE), "dry contact"),
        ),
    },
    EquipmentCategory.CONTROL_CABINET: {
        "protection_rating": ((re.compile(r"\bIP\s*(?:31|54|65)\b", re.IGNORECASE), ""),),
        "control_mode": (
            (re.compile(r"\bавтоматическ\w*\s+(?:режим\w*\s+)?с\s+телеметр\w*", re.IGNORECASE), "automatic with telemetry"),
            (re.compile(r"\bавтоматическ\w*", re.IGNORECASE), "automatic"),
            (re.compile(r"\bручн\w*", re.IGNORECASE), "manual"),
        ),
    },
}


def _unit_details(raw_unit: str) -> _Unit | None:
    unit = re.sub(r"\s+", "", raw_unit.casefold().replace("ё", "е"))
    if unit in {"м³/ч", "м3/ч", "m³/h", "m3/h", "м3/час", "м³/час", "m3/hour", "м³/с", "м3/с", "m3/s"}:
        return _Unit("flow", "m3/h" if unit.endswith(("/ч", "/час", "/h", "/hour")) else "m3/s")
    if unit in {"л/с", "l/s", "л/sec", "л/сек"}:
        return _Unit("flow", "l/s")
    if unit in {"л/мин", "l/min"}:
        return _Unit("flow", "l/min")
    if unit in {"мм", "mm"}:
        return _Unit("length", "mm")
    if unit in {"см", "cm"}:
        return _Unit("length", "cm")
    if unit in {"м", "m", "метр", "метра", "метров"}:
        return _Unit("length", "m")
    if unit in {"бар", "bar"}:
        return _Unit("pressure", "bar")
    if unit in {"кпа", "kpa"}:
        return _Unit("pressure", "kPa")
    if unit in {"мпа", "mpa"}:
        return _Unit("pressure", "MPa")
    if unit in {"па", "pa"}:
        return _Unit("pressure", "Pa")
    if unit in {"кв", "kv"}:
        return _Unit("voltage", "kV")
    if unit in {"в", "v", "вольт", "вольта", "вольтов"}:
        return _Unit("voltage", "V")
    if unit in {"мв", "mv"}:
        return _Unit("voltage", "mV")
    if unit in {"ка", "ka"}:
        return _Unit("current", "kA")
    if unit in {"а", "a", "ампер", "ампера", "ампер"}:
        return _Unit("current", "A")
    if unit in {"ма", "ma"}:
        return _Unit("current", "mA")
    if unit in {"%", "процент", "процента", "процентов"}:
        return _Unit("percent", "%")
    if unit in {"°c", "°с", "℃", "градусc", "градусс"}:
        return _Unit("temperature", "°C")
    if unit in {"°f", "°ф"}:
        return _Unit("temperature", "°F")
    if unit in {"°k", "°к"}:
        return _Unit("temperature", "K")
    if unit in {"шт", "шт.", "единица", "единиц", "единицы"}:
        return _Unit("count", "units")
    return None


def _number_value(raw: str) -> int | float:
    normalized = raw.replace(",", ".")
    value = float(normalized)
    if not isfinite(value):
        raise ValueError("non-finite numeric value")
    return int(value) if value.is_integer() else value


def _source_excerpt(text: str, start: int, end: int) -> str:
    left = max(text.rfind("\n", 0, start), text.rfind(";", 0, start), text.rfind(".", 0, start)) + 1
    right_candidates = [position for char in "\n;.!?" if (position := text.find(char, end)) >= 0]
    right = min(right_candidates) if right_candidates else len(text)
    return text[left:right].strip()[:240]


def _find_field(
    text: str, category: EquipmentCategory, number_start: int, number_end: int
) -> tuple[str | None, re.Match[str] | None, bool]:
    candidates: list[tuple[int, int, str, re.Match[str], bool]] = []
    for rule in _FIELD_RULES[category]:
        for alias in rule.aliases:
            for match in alias.finditer(text):
                if match.end() <= number_start:
                    distance = number_start - match.end()
                    precedes_value = True
                elif match.start() >= number_end:
                    distance = match.start() - number_end
                    precedes_value = False
                else:
                    distance = 0
                    precedes_value = True
                if distance <= 48:
                    candidates.append((distance, match.start(), rule.key, match, precedes_value))
    if not candidates:
        return None, None, False
    # Technical prose normally names a field before its value. Prefer that
    # explicit label so a following field does not steal the preceding number.
    preceding = [candidate for candidate in candidates if candidate[4]]
    if preceding:
        candidates = preceding
    candidates.sort(key=lambda candidate: (candidate[0], -candidate[1]))
    best = candidates[0]
    competing = [item for item in candidates[1:] if item[0] <= best[0] + 2 and item[2] != best[2]]
    return best[2], best[3], bool(competing)


def _operator_for(text: str, number_start: int, field_match: re.Match[str] | None) -> str | None:
    window_start = max(0, number_start - 42)
    if field_match is not None:
        window_start = max(window_start, field_match.end() - 28)
    preceding = text[window_start:number_start]
    operators = []
    for match in _COMPARATOR_RE.finditer(preceding):
        if match.group(0).casefold() in {"от", "до"}:
            trailing = text[window_start + match.end():number_start]
            if trailing.strip(" \t:=,()"):
                continue
        operators.append(match)
    if not operators:
        return None
    latest = operators[-1]
    if number_start - (window_start + latest.end()) > 22:
        return None
    if latest.lastgroup == "gte":
        return "gte"
    if latest.lastgroup == "lte":
        return "lte"
    return "eq"


def _field_schema(category: EquipmentCategory, field: str, equipment_type: str | None) -> tuple[str, str | None] | None:
    schema = CATEGORY_FIELDS[category]
    if category is EquipmentCategory.SENSOR and field in {"range_min", "range_max"}:
        if equipment_type not in SENSOR_RANGE_UNITS:
            return None
        unit, _ = SENSOR_RANGE_UNITS[equipment_type]
        return "number", unit
    return schema.get(field)


def _add_requirement(
    *,
    target: list[ExtractedRequirement],
    ambiguities: list[AmbiguousFragment],
    text: str,
    category: EquipmentCategory,
    equipment_type: str | None,
    field: str,
    value: int | float | str,
    operator: str | None,
    source_start: int,
    source_end: int,
    source_unit: str | None = None,
    upper_value: int | float | None = None,
    upper_source_unit: str | None = None,
    forced_clarification: str | None = None,
) -> None:
    schema = _field_schema(category, field, equipment_type)
    if schema is None:
        reason = "Для распознавания этого диапазона нужен однозначно определённый тип датчика."
        excerpt = _source_excerpt(text, source_start, source_end)
        ambiguities.append(AmbiguousFragment(text=excerpt or text[source_start:source_end], reason=reason))
        return
    expected_type, target_unit = schema
    canonical_value: int | float | str = value
    canonical_upper = upper_value
    unit_compatible = True
    clarification = forced_clarification

    if expected_type in {"number", "integer"}:
        if not isinstance(value, (int, float)):
            return
        if source_unit is None:
            unit_compatible = False
            clarification = clarification or "Не указана единица измерения."
        elif target_unit is not None:
            normalized = normalize_unit_value(value, source_unit, target_unit)
            if normalized is None:
                unit_compatible = False
                clarification = clarification or f"Единица {source_unit} несовместима с полем ({target_unit})."
            else:
                canonical_value = int(normalized) if expected_type == "integer" and normalized.is_integer() else normalized
                if upper_value is not None:
                    normalized_upper = normalize_unit_value(
                        upper_value, upper_source_unit or source_unit, target_unit
                    )
                    if normalized_upper is None:
                        unit_compatible = False
                        clarification = clarification or f"Единица {source_unit} несовместима с полем ({target_unit})."
                    else:
                        canonical_upper = normalized_upper
        if expected_type == "integer" and isinstance(canonical_value, float) and not canonical_value.is_integer():
            unit_compatible = False
            clarification = clarification or "Для этого поля требуется целое значение."
        if operator is None:
            clarification = clarification or "Не указан оператор сравнения; выберите его перед применением."
    if not unit_compatible:
        operator = None

    unambiguous = clarification is None and operator is not None
    confidence = 0.97 if unambiguous else 0.58
    excerpt = _source_excerpt(text, source_start, source_end)
    target.append(
        ExtractedRequirement(
            field=field,
            type=expected_type,  # type: ignore[arg-type]
            value=canonical_value,
            upper_value=canonical_upper,
            unit=target_unit if unit_compatible else source_unit,
            source_unit=source_unit,
            unit_compatible=unit_compatible,
            operator=operator,  # type: ignore[arg-type]
            confidence=confidence,
            unambiguous=unambiguous,
            source_text=excerpt or text[source_start:source_end],
            clarification=clarification,
        )
    )
    if clarification:
        ambiguities.append(AmbiguousFragment(text=excerpt or text[source_start:source_end], reason=clarification))


def _classify_category(text: str, ambiguities: list[AmbiguousFragment]) -> tuple[EquipmentCategory | None, float, bool]:
    found: set[EquipmentCategory] = set()
    for category, patterns in _CATEGORY_RULES.items():
        if any(pattern.search(text) for pattern in patterns):
            found.add(category)
    if len(found) == 1:
        return next(iter(found)), 0.99, True
    if len(found) > 1:
        ambiguities.append(
            AmbiguousFragment(text=text[:240], reason="В заявке упомянуто несколько категорий оборудования.")
        )
    return None, 0.0, False


def _classify_type(
    text: str, category: EquipmentCategory, ambiguities: list[AmbiguousFragment]
) -> tuple[str | None, float, bool]:
    found: list[tuple[str, re.Match[str]]] = []
    for rule in _TYPE_RULES[category]:
        match = rule.pattern.search(text)
        if match:
            found.append((rule.value, match))
    values = {value for value, _ in found}
    if len(values) == 1:
        value, match = found[0]
        return value, 0.97, True
    if len(values) > 1:
        ambiguities.append(
            AmbiguousFragment(
                text=text[:240], reason="Найдено несколько возможных типов оборудования; выберите тип вручную."
            )
        )
    return None, 0.0, False


def _extract_text_requirements(
    text: str,
    category: EquipmentCategory,
    equipment_type: str | None,
    requirements: list[ExtractedRequirement],
    ambiguities: list[AmbiguousFragment],
) -> None:
    for field, rules in _TEXT_RULES.get(category, {}).items():
        schema = _field_schema(category, field, equipment_type)
        if schema is None or schema[0] != "text":
            continue
        matches: list[tuple[str, re.Match[str]]] = []
        for pattern, value in rules:
            if value:
                matches.extend((value, match) for match in pattern.finditer(text))
            else:
                matches.extend((match.group(0).upper().replace(" ", ""), match) for match in pattern.finditer(text))
        unique_values = {value for value, _ in matches}
        if len(unique_values) > 1:
            match = matches[0][1]
            ambiguities.append(
                AmbiguousFragment(text=_source_excerpt(text, match.start(), match.end()), reason=f"Для поля {field} найдены разные значения.")
            )
            continue
        if not matches:
            if field == "medium" and re.search(r"\b(?:сред\w*|вод\w*|жидкост\w*)\b", text, re.IGNORECASE):
                mention = re.search(r"\b(?:сред\w*|вод\w*|жидкост\w*)\b", text, re.IGNORECASE)
                assert mention is not None
                ambiguities.append(
                    AmbiguousFragment(
                        text=_source_excerpt(text, mention.start(), mention.end()),
                        reason="Рабочая среда названа слишком общо; каталог различает чистую, технологическую и сточную воду.",
                    )
                )
            continue
        value, match = matches[0]
        requirements.append(
            ExtractedRequirement(
                field=field,
                type="text",
                value=value,
                unit=None,
                source_unit=None,
                operator="eq",
                confidence=0.96,
                unambiguous=True,
                source_text=_source_excerpt(text, match.start(), match.end()),
            )
        )


def _numeric_range_pairs(
    text: str,
    category: EquipmentCategory,
    equipment_type: str | None,
    requirements: list[ExtractedRequirement],
    ambiguities: list[AmbiguousFragment],
) -> set[int]:
    """Parse explicit “от X до Y” bounds as one between requirement."""
    consumed: set[int] = set()
    if category is EquipmentCategory.SENSOR:
        # Sensor ranges map to two separate catalog fields and are handled below.
        return consumed
    numbers = list(_NUMBER_RE.finditer(text))
    for first, second in zip(numbers, numbers[1:]):
        prefix = text[max(0, first.start() - 42):first.start()]
        if not re.search(r"\bот\s*$", prefix, re.IGNORECASE):
            continue
        first_unit_match = _UNIT_RE.match(text, first.end())
        connector_start = first_unit_match.end() if first_unit_match else first.end()
        between = text[connector_start:second.start()]
        if not re.fullmatch(r"\s*(?:до|[-–—])\s*", between, re.IGNORECASE):
            continue
        field, _, ambiguous_field = _find_field(text, category, first.start(), first.end())
        if field is None:
            continue
        schema = _field_schema(category, field, equipment_type)
        if schema is None or schema[0] not in {"number", "integer"}:
            continue

        second_unit_match = _UNIT_RE.match(text, second.end())
        first_raw_unit = first_unit_match.group("unit") if first_unit_match else None
        second_raw_unit = second_unit_match.group("unit") if second_unit_match else None
        first_info = _unit_details(first_raw_unit) if first_raw_unit else None
        second_info = _unit_details(second_raw_unit) if second_raw_unit else None
        effective_first = first_info or second_info
        effective_second = second_info or first_info
        source_end = second_unit_match.end() if second_unit_match else second.end()
        low = _number_value(first.group("number"))
        high = _number_value(second.group("number"))
        if high < low:
            ambiguities.append(AmbiguousFragment(text=text[first.start():source_end], reason="Верхняя граница меньше нижней."))
            consumed.update((first.start(), second.start()))
            continue
        if not effective_first or not effective_second or effective_first.dimension != effective_second.dimension:
            ambiguities.append(AmbiguousFragment(text=text[first.start():source_end], reason="Не удалось подтвердить совместимость единиц диапазона."))
            consumed.update((first.start(), second.start()))
            continue
        clarification = None
        if ambiguous_field:
            clarification = "Проверьте, к какому техническому полю относится диапазон."
        _add_requirement(
            target=requirements,
            ambiguities=ambiguities,
            text=text,
            category=category,
            equipment_type=equipment_type,
            field=field,
            value=low,
            upper_value=high,
            source_unit=effective_first.canonical,
            upper_source_unit=effective_second.canonical,
            operator="between",
            source_start=first.start(),
            source_end=source_end,
            forced_clarification=clarification,
        )
        consumed.update((first.start(), second.start()))
    return consumed


def _sensor_range_pair(
    text: str,
    category: EquipmentCategory,
    equipment_type: str | None,
    requirements: list[ExtractedRequirement],
    ambiguities: list[AmbiguousFragment],
) -> set[int]:
    consumed: set[int] = set()
    if category is not EquipmentCategory.SENSOR or equipment_type not in SENSOR_RANGE_UNITS:
        return consumed
    range_pattern = re.compile(
        r"\bдиапазон\w*\s*(?:измерен\w*\s*)?(?:от\s*)?"
        r"(?P<low>[+-]?\d+(?:[.,]\d+)?)\s*"
        r"(?:(?P<low_unit>м³|м3|m3|мм|mm|см|cm|м|m|бар|bar|кПа|kPa|°[СC]|°[ФF]|℃|%))?\s*"
        r"(?:до|[-–—])\s*(?P<high>[+-]?\d+(?:[.,]\d+)?)\s*"
        r"(?P<high_unit>м³\s*/\s*ч|м3\s*/\s*ч|m3\s*/\s*h|мм|mm|см|cm|м|m|бар|bar|кПа|kPa|°\s*[СC]|°\s*[ФF]|℃|%)",
        re.IGNORECASE,
    )
    target_unit, _ = SENSOR_RANGE_UNITS[equipment_type]
    for match in range_pattern.finditer(text):
        source_unit = match.group("high_unit")
        low_unit = match.group("low_unit") or source_unit
        low_info = _unit_details(low_unit)
        high_info = _unit_details(source_unit)
        compatible = bool(low_info and high_info and low_info.dimension == high_info.dimension)
        reason = None if compatible else "Границы диапазона содержат несовместимые единицы."
        if compatible:
            low_value = _number_value(match.group("low"))
            high_value = _number_value(match.group("high"))
            if high_value < low_value:
                reason = "Верхняя граница диапазона меньше нижней."
            else:
                _add_requirement(
                    target=requirements,
                    ambiguities=ambiguities,
                    text=text,
                    category=category,
                    equipment_type=equipment_type,
                    field="range_min",
                    value=low_value,
                    operator="lte",
                    source_start=match.start(),
                    source_end=match.end(),
                    source_unit=low_info.canonical if low_info else low_unit,
                    forced_clarification=None if low_info and normalize_unit_value(low_value, low_info.canonical, target_unit) is not None else "Единица диапазона не соответствует выбранному типу датчика.",
                )
                _add_requirement(
                    target=requirements,
                    ambiguities=ambiguities,
                    text=text,
                    category=category,
                    equipment_type=equipment_type,
                    field="range_max",
                    value=high_value,
                    operator="gte",
                    source_start=match.start(),
                    source_end=match.end(),
                    source_unit=high_info.canonical if high_info else source_unit,
                    forced_clarification=None if high_info and normalize_unit_value(high_value, high_info.canonical, target_unit) is not None else "Единица диапазона не соответствует выбранному типу датчика.",
                )
        if reason:
            ambiguities.append(AmbiguousFragment(text=match.group(0), reason=reason))
        consumed.update(range(match.start(), match.end()))
    return consumed


def _validate_with_matching_schemas(
    text: str,
    category: EquipmentCategory,
    equipment_type: str | None,
    requirements: list[ExtractedRequirement],
    ambiguities: list[AmbiguousFragment],
) -> None:
    """Make sure every auto-applicable candidate is accepted by match request schemas."""
    for item in requirements:
        if not item.unambiguous or item.operator is None:
            continue
        raw_requirement = {
            "type": item.type,
            "unit": item.unit,
            "operator": item.operator,
            "value": item.value,
        }
        if item.upper_value is not None:
            raw_requirement["upper_value"] = item.upper_value
        try:
            checked = SpecificationRequirement.model_validate(raw_requirement)
            TenderMatchRequest.model_validate(
                {
                    "query": text or "validation",
                    "category": category,
                    "equipment_type": equipment_type,
                    "requirements": {item.field: checked.model_dump()},
                }
            )
        except (ValidationError, ValueError):
            item.unambiguous = False
            item.operator = None
            item.confidence = min(item.confidence, 0.5)
            item.clarification = "Распознанное значение не прошло проверку схемы требований; проверьте поле и значение."
            ambiguities.append(
                AmbiguousFragment(text=item.source_text, reason=item.clarification)
            )


def extract_requirements(
    request: RequirementsExtractionRequest | str,
) -> RequirementsExtractionResponse:
    """Extract only catalog-backed values whose labels and units have explicit rules."""
    if isinstance(request, str):
        request = RequirementsExtractionRequest(text=request)
    text = request.text
    ambiguities: list[AmbiguousFragment] = []
    category, category_confidence, category_unambiguous = _classify_category(text, ambiguities)
    equipment_type: str | None = None
    type_confidence = 0.0
    type_unambiguous = False
    requirements: list[ExtractedRequirement] = []

    if category is not None:
        equipment_type, type_confidence, type_unambiguous = _classify_type(text, category, ambiguities)
        if (
            category is EquipmentCategory.SENSOR
            and equipment_type is None
            and re.search(r"\bдиапазон\w*", text, re.IGNORECASE)
            and _NUMBER_RE.search(text)
        ):
            ambiguities.append(
                AmbiguousFragment(
                    text=text[:240], reason="Для единиц диапазона требуется уточнить тип датчика."
                )
            )
        consumed = _sensor_range_pair(text, category, equipment_type, requirements, ambiguities)
        consumed.update(_numeric_range_pairs(text, category, equipment_type, requirements, ambiguities))

        for number in _NUMBER_RE.finditer(text):
            if number.start() in consumed:
                continue
            field, field_match, ambiguous_field = _find_field(text, category, number.start(), number.end())
            if field is None:
                continue
            schema = _field_schema(category, field, equipment_type)
            if schema is None:
                excerpt = _source_excerpt(text, number.start(), number.end())
                ambiguities.append(
                    AmbiguousFragment(text=excerpt, reason="Нельзя однозначно определить единицу без типа оборудования.")
                )
                continue
            raw_unit_match = _UNIT_RE.match(text, number.end())
            raw_unit = raw_unit_match.group("unit") if raw_unit_match else None
            unit_info = _unit_details(raw_unit) if raw_unit else None

            # DN/Ду and an explicitly named motor count have fixed catalog units.
            before_number = text[max(0, number.start() - 25):number.start()]
            if raw_unit is None and field == "nominal_diameter" and re.search(r"\b(?:DN|Ду)\s*$", before_number, re.IGNORECASE):
                raw_unit, unit_info = "мм", _Unit("length", "mm")
            elif raw_unit is None and field == "motor_count" and re.search(r"двигател\w*\s*$", before_number, re.IGNORECASE):
                raw_unit, unit_info = "шт.", _Unit("count", "units")

            expected_type, target_unit = schema
            if raw_unit is not None and unit_info is None:
                compatible_unit = False
            elif target_unit is None:
                compatible_unit = raw_unit is None
            elif unit_info is None:
                compatible_unit = False
            else:
                converted = normalize_unit_value(_number_value(number.group("number")), unit_info.canonical, target_unit)
                compatible_unit = converted is not None

            if raw_unit is not None and unit_info is None:
                target_label = target_unit or "без единицы"
                clarification = f"Единица {raw_unit.strip()} не поддерживается для поля ({target_label})."
            elif not compatible_unit:
                target_label = target_unit or "без единицы"
                clarification = f"Не удалось сопоставить единицу с полем ({target_label})."
            elif ambiguous_field:
                clarification = "Фрагмент может относиться к нескольким полям; проверьте сопоставление."
            else:
                clarification = None

            operator = _operator_for(text, number.start(), field_match)
            _add_requirement(
                target=requirements,
                ambiguities=ambiguities,
                text=text,
                category=category,
                equipment_type=equipment_type,
                field=field,
                value=_number_value(number.group("number")),
                operator=operator,
                source_start=number.start(),
                source_end=raw_unit_match.end() if raw_unit_match else number.end(),
                source_unit=(unit_info.canonical if unit_info else raw_unit.strip() if raw_unit else None),
                forced_clarification=clarification,
            )

        _extract_text_requirements(text, category, equipment_type, requirements, ambiguities)

        # If the same catalog field was mentioned more than once, none of its
        # values is applied automatically; the user must resolve the conflict.
        counts: dict[str, int] = {}
        for item in requirements:
            counts[item.field] = counts.get(item.field, 0) + 1
        for item in requirements:
            if counts[item.field] > 1:
                item.unambiguous = False
                item.operator = None
                item.confidence = min(item.confidence, 0.55)
                item.clarification = "Для этого поля распознано несколько значений; уточните нужное."
        for field, count in counts.items():
            if count > 1:
                ambiguity = AmbiguousFragment(
                    text="; ".join(item.source_text for item in requirements if item.field == field)[:240],
                    reason=f"Для поля {field} найдено несколько значений.",
                )
                if ambiguity not in ambiguities:
                    ambiguities.append(ambiguity)
        _validate_with_matching_schemas(text, category, equipment_type, requirements, ambiguities)

    elif not ambiguities and _NUMBER_RE.search(text):
        has_catalog_field = any(
            alias.search(text)
            for rules in _FIELD_RULES.values()
            for rule in rules
            for alias in rule.aliases
        )
        if has_catalog_field:
            ambiguities.append(
                AmbiguousFragment(
                    text=text[:240], reason="Нельзя сопоставить числовое требование без категории оборудования."
                )
            )

    warnings: list[str] = []
    pump_fields = {item.field for item in requirements if item.unambiguous}
    if category is EquipmentCategory.PUMP and {"flow", "head"}.issubset(pump_fields):
        warnings.append("Расход Q и напор H проверяются раздельно; рабочая точка насоса не подтверждается без Q-H кривой.")

    return RequirementsExtractionResponse(
        query=text,
        category=category,
        category_confidence=category_confidence,
        category_unambiguous=category_unambiguous,
        equipment_type=equipment_type,
        equipment_type_confidence=type_confidence,
        equipment_type_unambiguous=type_unambiguous,
        requirements=requirements,
        ambiguous_fragments=ambiguities,
        warnings=warnings,
    )
