from fastapi.testclient import TestClient

from app.main import app
from app.services.requirement_extraction import extract_requirements


client = TestClient(app)


def _by_field(result, field: str):
    return next(item for item in result.requirements if item.field == field)


def test_extracts_russian_pump_request_and_preserves_qh_warning() -> None:
    result = extract_requirements(
        "Нужен центробежный насос для чистой воды: расход Q не менее 2,5 л/с, "
        "напор H не менее 18 м, напряжение равно 380 В."
    )

    assert result.category == "pump"
    assert result.equipment_type == "centrifugal"
    assert _by_field(result, "flow").value == 9
    assert _by_field(result, "flow").unit == "m3/h"
    assert _by_field(result, "flow").operator == "gte"
    assert _by_field(result, "head").operator == "gte"
    assert _by_field(result, "voltage").value == 380
    assert _by_field(result, "voltage").operator == "eq"
    assert _by_field(result, "medium").value == "clean water"
    assert any("Q-H" in warning for warning in result.warnings)
    assert all(item.unambiguous for item in result.requirements)


def test_preserves_lte_and_eq_instead_of_using_ui_default_operator() -> None:
    result = extract_requirements("Задвижка: класс давления не более 16 бар, DN равно 50 мм.")

    assert result.category == "valve"
    assert _by_field(result, "pressure_class").operator == "lte"
    assert _by_field(result, "nominal_diameter").operator == "eq"
    assert _by_field(result, "nominal_diameter").value == 50


def test_symbolic_comparison_operators_are_preserved() -> None:
    result = extract_requirements("Насос: расход Q >= 10 м3/ч, напор H <= 25 м.")

    assert _by_field(result, "flow").operator == "gte"
    assert _by_field(result, "head").operator == "lte"


def test_incompatible_unit_is_never_converted_to_another_dimension() -> None:
    result = extract_requirements("Насос: напор не менее 10 В.")
    head = _by_field(result, "head")

    assert head.value == 10
    assert head.unit == "V"
    assert not head.unit_compatible
    assert head.operator is None


def test_numeric_requirement_without_category_requires_clarification() -> None:
    result = extract_requirements("Расход Q не менее 10 м3/ч.")

    assert result.category is None
    assert result.requirements == []
    assert result.ambiguous_fragments


def test_normalizes_units_and_decimal_values_without_cross_dimension_conversion() -> None:
    result = extract_requirements(
        "Насос: расход Q от 1,25 л/с, напор H до 2500 см, напряжение равно 0,38 кВ."
    )

    assert _by_field(result, "flow").value == 4.5
    assert _by_field(result, "flow").unit == "m3/h"
    assert _by_field(result, "head").value == 25
    assert _by_field(result, "head").unit == "m"
    assert _by_field(result, "voltage").value == 380
    assert _by_field(result, "voltage").unit == "V"
    assert all(item.unambiguous for item in result.requirements)


def test_marks_numeric_value_without_comparator_for_clarification() -> None:
    result = extract_requirements("Насос, расход Q 10 м3/ч.")
    flow = _by_field(result, "flow")

    assert flow.value == 10
    assert flow.unit == "m3/h"
    assert flow.operator is None
    assert not flow.unambiguous
    assert flow.clarification and "оператор" in flow.clarification
    assert result.ambiguous_fragments


def test_missing_requirements_are_not_invented() -> None:
    result = extract_requirements("Нужен насос.")

    assert result.category == "pump"
    assert result.requirements == []
    assert result.ambiguous_fragments == []


def test_generic_medium_is_flagged_instead_of_mapped_to_a_catalog_value() -> None:
    result = extract_requirements("Насос для воды, расход не менее 5 м3/ч.")

    assert not any(item.field == "medium" for item in result.requirements)
    assert any("Рабочая среда названа слишком общо" in item.reason for item in result.ambiguous_fragments)


def test_explicit_from_to_range_becomes_one_between_requirement() -> None:
    result = extract_requirements("Расходомер: диапазон измерения расхода от 2 до 12 м3/ч.")
    requirement = _by_field(result, "measuring_range")

    assert requirement.value == 2
    assert requirement.upper_value == 12
    assert requirement.operator == "between"
    assert requirement.unambiguous


def test_conflicting_categories_are_flagged_instead_of_guessed() -> None:
    result = extract_requirements("Нужен насос или задвижка для объекта.")

    assert result.category is None
    assert not result.category_unambiguous
    assert any("несколько категорий" in item.reason for item in result.ambiguous_fragments)


def test_sensor_range_and_supply_voltage_are_extracted_with_catalog_units() -> None:
    result = extract_requirements(
        "Датчик давления, диапазон от 0 до 10 бар, напряжение питания равно 24 В."
    )

    assert result.category == "sensor"
    assert result.equipment_type == "pressure"
    assert _by_field(result, "range_min").value == 0
    assert _by_field(result, "range_min").operator == "lte"
    assert _by_field(result, "range_max").value == 10
    assert _by_field(result, "range_max").operator == "gte"
    assert _by_field(result, "supply_voltage").value == 24
    assert all(item.unambiguous for item in result.requirements)


def test_extract_endpoint_is_local_and_returns_reviewable_schema() -> None:
    response = client.post(
        "/api/requirements/extract",
        json={"text": "Насос: расход Q не менее 12 м3/ч."},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "pump"
    assert body["requirements"][0]["field"] == "flow"
    assert body["requirements"][0]["unit"] == "m3/h"
    assert body["requirements"][0]["operator"] == "gte"
