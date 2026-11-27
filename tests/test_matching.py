from datetime import UTC, datetime

import pytest
from sqlalchemy.dialects import postgresql
from pydantic import ValidationError

from app.schemas.matching import TenderMatchRequest
from app.services.compatibility import classify_compatibility
from app.services.matching import build_search_statement


def _request(requirements: dict) -> TenderMatchRequest:
    return TenderMatchRequest.model_validate(
        {
            "query": "pump request",
            "category": "pump",
            "requirements": requirements,
            "top_k": 5,
        }
    )


def _requirement(name: str, value, operator="eq", unit="V", kind="number") -> dict:
    return {name: {"type": kind, "unit": unit, "operator": operator, "value": value}}


def test_incompatible_voltage_is_rejected() -> None:
    request = _request(_requirement("voltage", 400))
    result = classify_compatibility(
        {"voltage": {"type": "number", "unit": "V", "value": 230}}, request.requirements
    )
    assert result.status == "incompatible"
    assert result.incompatible_requirements == ("voltage",)


def test_insufficient_flow_and_head_are_rejected_separately() -> None:
    flow_request = _request(_requirement("flow", 20, "gte", "m3/h"))
    flow_result = classify_compatibility(
        {"flow": {"type": "number", "unit": "m3/h", "value": 18.6}},
        flow_request.requirements,
    )
    head_request = _request(_requirement("head", 30, "gte", "m"))
    head_result = classify_compatibility(
        {"head": {"type": "number", "unit": "m", "value": 28.4}},
        head_request.requirements,
    )
    assert flow_result.status == "incompatible"
    assert head_result.status == "incompatible"


def test_missing_required_specification_is_unknown_not_compatible() -> None:
    request = _request(_requirement("flow", 20, "gte", "m3/h"))
    result = classify_compatibility({}, request.requirements)
    assert result.status == "unknown"
    assert result.unknown_requirements == ("flow",)


def test_empty_requirement_set_is_not_reported_as_confirmed() -> None:
    result = classify_compatibility({}, {})

    assert result.status == "not_specified"
    assert result.matched_requirements == ()
    assert result.unknown_requirements == ()


def test_known_failure_takes_precedence_over_another_missing_specification() -> None:
    requirements = {
        **_requirement("voltage", 400),
        **_requirement("flow", 20, "gte", "m3/h"),
    }
    request = _request(requirements)
    result = classify_compatibility(
        {"voltage": {"type": "number", "unit": "V", "value": 230}}, request.requirements
    )
    assert result.status == "incompatible"
    assert result.unknown_requirements == ("flow",)


def test_normalizes_convertible_flow_pressure_and_temperature_units() -> None:
    pump = TenderMatchRequest.model_validate(
        {
            "query": "flow in liters per second",
            "category": "pump",
            "requirements": {
                "flow": {"type": "number", "unit": "L/s", "operator": "gte", "value": 1}
            },
        }
    )
    valve = TenderMatchRequest.model_validate(
        {
            "query": "pressure in kPa",
            "category": "valve",
            "requirements": {
                "pressure_class": {
                    "type": "number", "unit": "kPa", "operator": "gte", "value": 1600
                }
            },
        }
    )
    sensor = TenderMatchRequest.model_validate(
        {
            "query": "temperature in Fahrenheit",
            "category": "sensor",
            "equipment_type": "temperature",
            "requirements": {
                "range_max": {"type": "number", "unit": "°F", "operator": "gte", "value": 212}
            },
        }
    )
    assert pump.requirements["flow"].unit == "m3/h"
    assert pump.requirements["flow"].value == 3.6
    assert valve.requirements["pressure_class"].unit == "bar"
    assert valve.requirements["pressure_class"].value == 16
    assert sensor.requirements["range_max"].unit == "°C"
    assert sensor.requirements["range_max"].value == 100


def test_sql_applies_category_and_technical_filters_before_vector_ranking() -> None:
    request = _request(
        {
            **_requirement("flow", 20, "gte", "m3/h"),
            **_requirement("voltage", 400),
        }
    )
    statement = build_search_statement(request, [0.0] * 1536)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    where = sql.index("WHERE")
    order_by = sql.index("ORDER BY")
    limit = sql.index("LIMIT")
    assert "equipment.category" in sql[where:order_by]
    assert "equipment.specifications" in sql[where:order_by]
    assert " <=> " in sql[order_by:limit]
    assert where < order_by < limit
    assert statement._limit_clause.value == 5


def test_search_without_category_runs_globally_and_keeps_empty_requirements() -> None:
    request = TenderMatchRequest.model_validate({
        "query": "move liquid through the pipeline",
        "category": None,
        "requirements": {},
        "top_k": 5,
    })
    statement = build_search_statement(request, [0.0] * 1536)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    where = sql.index("WHERE")
    order_by = sql.index("ORDER BY")

    assert request.category is None
    assert request.equipment_type is None
    assert request.requirements == {}
    assert "equipment.category" not in sql[where:order_by]
    assert "equipment.embedding IS NOT NULL" in sql[where:order_by]
    assert " <=> " in sql[order_by:]


def test_category_specific_requirements_cannot_be_sent_without_category() -> None:
    with pytest.raises(ValidationError, match="category is required"):
        TenderMatchRequest.model_validate({
            "query": "pump with minimum flow",
            "category": None,
            "requirements": {
                "flow": {"type": "number", "unit": "m3/h", "operator": "gte", "value": 10},
            },
        })


def test_exact_query_materializes_filtered_candidates_before_vector_sort() -> None:
    request = _request(_requirement("flow", 20, "gte", "m3/h")).model_copy(update={"exact": True})
    statement = build_search_statement(request, [1.0] + [0.0] * 1535)
    sql = str(statement.compile(dialect=postgresql.dialect()))
    assert "match_candidates AS MATERIALIZED" in sql
    assert sql.index("WHERE") < sql.index("ORDER BY") < sql.index("LIMIT")
    assert " <=> " in sql


def test_pump_results_cannot_claim_a_verified_duty_point() -> None:
    request = _request(_requirement("flow", 20, "gte", "m3/h"))
    from app.models import Equipment
    from app.services.matching import _to_item

    equipment = Equipment(
        id=1,
        sku="TM-PMP-TEST",
        category="pump",
        equipment_type="centrifugal",
        model_name="Test pump",
        vendor="Synthetic test vendor",
        description="Test only",
        specifications={"flow": {"value": 22.0, "type": "number", "unit": "m3/h"}},
        embedding_model="text-embedding-3-small",
        created_at=datetime.now(UTC),
    )
    result = _to_item(equipment, 0.1, request, "confirmed")
    assert result is not None
    assert result.pump_working_point_verified is False
    assert "Q-H" in result.technical_note


def test_search_item_with_no_required_parameters_is_not_marked_confirmed() -> None:
    from app.models import Equipment
    from app.services.matching import _to_item

    request = _request({})
    equipment = Equipment(
        id=1,
        sku="TM-PMP-NO-REQ",
        category="pump",
        equipment_type="centrifugal",
        model_name="Test pump",
        vendor="Synthetic test vendor",
        description="Test only",
        specifications={},
        embedding_model="text-embedding-3-small",
        created_at=datetime.now(UTC),
    )

    result = _to_item(equipment, 0.1, request, "confirmed")
    assert result is not None
    assert result.compatibility_status == "not_specified"
    assert result.compatible is None
    assert result.matched_requirements == []
