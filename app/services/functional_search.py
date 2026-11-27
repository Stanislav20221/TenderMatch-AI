"""Conservative, catalog-backed functional intent and compatibility checks.

This module is deliberately local and deterministic. It proposes an intent for
global search but never turns that proposal into a SQL category filter.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Literal

from app.schemas.specifications import EquipmentCategory

FunctionalStatus = Literal["confirmed", "review", "incompatible", "not_assessed"]
CheckStatus = Literal["confirmed", "review", "incompatible"]


@dataclass(frozen=True)
class FunctionalCheck:
    capability: str
    status: CheckStatus
    requirement: str
    evidence: str | None
    reason: str


@dataclass(frozen=True)
class FunctionalIntent:
    kind: str
    category: EquipmentCategory
    label: str
    embedding_hint: str
    required_medium: str | None = None


@dataclass(frozen=True)
class FunctionalAssessment:
    status: FunctionalStatus
    checks: tuple[FunctionalCheck, ...]


_MEASURE = r"измер\w*|контрол\w*|монитор\w*|сним\w*|передав\w*|отображ\w*|регистр\w*|определ\w*|показан\w*|уч[её]т\w*|measure\w*|monitor\w*|transmit\w*"
_CONTROL = r"управлен\w*|управля\w*|включ\w*|отключ\w*|пуск\w*|останов\w*|защит\w*|автомат\w*|control\w*|protect\w*|start\w*|stop\w*"


def _text(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold().replace("ё", "е")


def _has(text: str, pattern: str) -> bool:
    return re.search(pattern, text, re.IGNORECASE) is not None


def infer_functional_intent(query: str) -> FunctionalIntent | None:
    """Infer one high-confidence functional goal; ambiguous multi-goal text stays unset."""
    text = _text(query)
    candidates: list[FunctionalIntent] = []

    has_pressure = _has(text, r"давлен\w*|pressure")
    has_flow = _has(text, r"расход\w*|поток\w*|flow\b") or (
        _has(text, r"объ?[её]м\w*|количеств\w*|volume\w*|amount\w*")
        and _has(text, r"проход\w*|протека\w*|трубопровод\w*|за\s+единиц\w*\s+времен\w*|per\s+(?:unit\s+of\s+)?time")
    )
    has_measure = _has(text, _MEASURE)
    if has_pressure and has_measure:
        candidates.append(FunctionalIntent(
            "pressure_measurement", EquipmentCategory.SENSOR,
            "измерение давления", "sensor measured_parameter pressure continuous value output signal",
        ))
    if has_flow and has_measure:
        candidates.append(FunctionalIntent(
            "flow_measurement", EquipmentCategory.FLOW_METER,
            "измерение расхода жидкости", "flow_meter measure flow measuring_range volume rate",
        ))

    liquid = r"вод\w*|жидк\w*|сред\w*|water\b|liquid\w*"
    transfer = r"перекач\w*|перемещ\w*|перемест\w*|транспортир\w*|подним\w*|поднять\w*|pum[p]?\w*|transfer\w*"
    if _has(text, transfer) and _has(text, liquid):
        clean_water = _has(text, r"чист\w*\s+вод\w*|clean\s+water")
        candidates.append(FunctionalIntent(
            "liquid_transfer", EquipmentCategory.PUMP,
            "перекачивание жидкости", "pump transfer liquid water purpose medium flow head",
            "clean water" if clean_water else None,
        ))

    valve_action = _has(text, r"перекры\w*|откры\w*|закры\w*|герметичн\w*|shut\w*|open\w*|close\w*")
    flow_path = _has(text, r"подач\w*|проход\w*|трубопровод\w*|поток\w*|line\b|pipeline\b|flow\b")
    external_signal = _has(text, r"сигнал\w*|команд\w*|автомат\w*|внешн\w*|дистанц\w*|signal\w*|command\w*|remote\w*")
    if valve_action and flow_path and external_signal:
        candidates.append(FunctionalIntent(
            "externally_controlled_valve", EquipmentCategory.VALVE,
            "управляемое перекрытие потока", "valve external actuator control signal open close tight shutoff",
        ))

    pump_load = _has(text, r"насос\w*|двигател\w*|агрегат\w*|motor\w*|pump\w*")
    cabinet_action = _has(text, _CONTROL)
    if pump_load and cabinet_action and _has(text, r"нескольк\w*|нескольк\w*|автомат\w*|диспетчер\w*|телеметр\w*|overload\w*|dispatch\w*"):
        candidates.append(FunctionalIntent(
            "automatic_pump_control", EquipmentCategory.CONTROL_CABINET,
            "автоматическое управление насосами", "control_cabinet pump_control automatic motor_count overload protection alarms telemetry dispatch",
        ))

    return candidates[0] if len(candidates) == 1 else None


def intent_for_request(request) -> FunctionalIntent | None:
    """Use inferred intent only for global search; an explicit category wins."""
    if request.category is not None:
        return None
    return infer_functional_intent(request.query)


def functional_embedding_hint(query: str) -> str | None:
    intent = infer_functional_intent(query)
    if intent is None:
        return None
    return (
        "Functional goal inferred from the request (ranking hint only; no category filter): "
        f"category={intent.category.value}; function={intent.embedding_hint}."
    )


def _spec(specifications: dict, name: str) -> tuple[object, str | None] | None:
    value = specifications.get(name)
    if not isinstance(value, dict) or "value" not in value:
        return None
    return value["value"], value.get("unit") if isinstance(value.get("unit"), str) else None


def _check(
    capability: str,
    status: CheckStatus,
    requirement: str,
    evidence: str | None,
    reason: str,
) -> FunctionalCheck:
    return FunctionalCheck(capability, status, requirement, evidence, reason)


def assess_functional_compatibility(equipment, intent: FunctionalIntent | None) -> FunctionalAssessment:
    """Assess only facts represented by the current catalog; missing facts need review."""
    if intent is None:
        return FunctionalAssessment("not_assessed", ())

    category = EquipmentCategory(equipment.category)
    if category is not intent.category:
        check = _check(
            "equipment_role", "incompatible", intent.category.value,
            category.value, "Категория товара противоречит распознанной функции запроса.",
        )
        return FunctionalAssessment("incompatible", (check,))

    specs = equipment.specifications
    checks: list[FunctionalCheck] = []
    if intent.kind == "pressure_measurement":
        measured = _spec(specs, "measured_parameter")
        if measured is None:
            checks.append(_check("measured_parameter", "review", "pressure", None, "Измеряемая величина не указана."))
        elif measured[0] != "pressure":
            checks.append(_check("measured_parameter", "incompatible", "pressure", str(measured[0]), "Датчик измеряет другую величину."))
        else:
            checks.append(_check("measured_parameter", "confirmed", "pressure", "pressure", "Измеряемая величина подтверждена каталогом."))

        signal = _spec(specs, "output_signal")
        if signal is None:
            checks.append(_check("value_output", "review", "continuous value for automation", None, "Тип выходного сигнала не указан."))
        elif str(signal[0]).casefold() == "dry contact":
            checks.append(_check("value_output", "incompatible", "continuous value for automation", str(signal[0]), "Сухой контакт не передаёт непрерывное измеренное значение."))
        else:
            checks.append(_check("value_output", "confirmed", "continuous value for automation", str(signal[0]), "Каталог указывает выходной сигнал для передачи измерения."))

    elif intent.kind == "flow_measurement":
        value = _spec(specs, "measuring_range")
        if value is None:
            checks.append(_check("measuring_range", "review", "measures flow", None, "Диапазон измерения расхода отсутствует."))
        elif value[1] == "m3/h" and type(value[0]) in (int, float) and value[0] > 0:
            checks.append(_check("measuring_range", "confirmed", "measures flow", f"{value[0]} {value[1]}", "Тип и диапазон расходомера указаны в каталоге."))
        else:
            checks.append(_check("measuring_range", "review", "measures flow", str(value[0]), "Диапазон расхода имеет неподтверждённый формат."))

    elif intent.kind == "liquid_transfer":
        medium = _spec(specs, "medium")
        checks.append(_check(
            "equipment_role", "confirmed", "transfers liquid", equipment.equipment_type,
            "Категория каталога — насос; конкретная рабочая точка этим не подтверждается.",
        ))
        if medium is None:
            checks.append(_check("medium", "review", "liquid medium", None, "Рабочая среда насоса не указана."))
        elif intent.required_medium is not None and str(medium[0]).casefold() != intent.required_medium:
            checks.append(_check("medium", "incompatible", intent.required_medium, str(medium[0]), "Каталог указывает другую рабочую среду."))
        elif any(token in str(medium[0]).casefold() for token in ("water", "wastewater")):
            checks.append(_check("medium", "confirmed", "liquid medium", str(medium[0]), "Каталог указывает водную рабочую среду."))
        else:
            checks.append(_check("medium", "review", "liquid medium", str(medium[0]), "Совместимость рабочей среды требует инженерной проверки."))

    elif intent.kind == "externally_controlled_valve":
        design = _spec(specs, "valve_design")
        if design is not None and design[0] == "check":
            checks.append(_check("external_actuation", "incompatible", "external signal opens and closes valve", "check", "Обратный клапан срабатывает от потока и не управляется внешним сигналом."))
        else:
            checks.append(_check("external_actuation", "review", "external signal opens and closes valve", None, "В схеме каталога нет подтверждения привода или входа внешнего управления."))
        checks.append(_check("tight_shutoff", "review", "tight shutoff", None, "Герметичность закрытия не описана в каталоге."))

    elif intent.kind == "automatic_pump_control":
        if equipment.equipment_type == "telemetry":
            checks.append(_check("pump_control", "incompatible", "controls pump motors", "telemetry", "Тип telemetry подтверждает телеметрию, но не управление насосными двигателями."))
        elif equipment.equipment_type in {"pump_control", "booster_control", "lift_station"}:
            checks.append(_check("pump_control", "confirmed", "controls pump motors", equipment.equipment_type, "Тип шкафа предназначен для управления насосным агрегатом."))
        else:
            checks.append(_check("pump_control", "review", "controls pump motors", equipment.equipment_type, "Назначение шкафа не подтверждено."))

        mode = _spec(specs, "control_mode")
        if mode is None:
            checks.append(_check("automatic_mode", "review", "automatic", None, "Режим управления не указан."))
        elif str(mode[0]).casefold() == "manual":
            checks.append(_check("automatic_mode", "incompatible", "automatic", str(mode[0]), "Ручной режим противоречит автоматическому управлению."))
        elif str(mode[0]).casefold() in {"automatic", "automatic with telemetry"}:
            checks.append(_check("automatic_mode", "confirmed", "automatic", str(mode[0]), "Автоматический режим указан в каталоге."))
        else:
            checks.append(_check("automatic_mode", "review", "automatic", str(mode[0]), "Режим не распознан как автоматический."))

        motor_count = _spec(specs, "motor_count")
        if motor_count is None:
            checks.append(_check("motor_count", "review", "at least two motors", None, "Количество управляемых агрегатов не указано."))
        elif type(motor_count[0]) is int and motor_count[0] >= 2:
            checks.append(_check("motor_count", "confirmed", "at least two motors", str(motor_count[0]), "Число управляемых агрегатов соответствует запросу нескольких насосов."))
        else:
            checks.append(_check("motor_count", "incompatible", "at least two motors", str(motor_count[0]), "Каталог указывает меньше двух управляемых агрегатов."))

        checks.extend((
            _check("overload_protection", "review", "motor overload protection", None, "В текущей схеме нет поля защиты двигателя от перегрузки."),
            _check("alarms_and_dispatch", "review", "alarms and dispatch signals", None, "Аварийные состояния и передача сигналов не описаны отдельными полями каталога."),
        ))

    statuses = {check.status for check in checks}
    if "incompatible" in statuses:
        status: FunctionalStatus = "incompatible"
    elif "review" in statuses:
        status = "review"
    else:
        status = "confirmed"
    return FunctionalAssessment(status, tuple(checks))
