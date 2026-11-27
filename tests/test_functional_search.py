import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from app.schemas.matching import TenderMatchRequest
from app.services.embedding_text import tender_embedding_text
from app.services.functional_search import (
    assess_functional_compatibility,
    infer_functional_intent,
    intent_for_request,
)
from app.services.matching import _candidate_request, build_search_statement, search_equipment


ROOT = Path(__file__).resolve().parents[1]
CATALOG = json.loads((ROOT / "data" / "catalog.json").read_text(encoding="utf-8"))
CASES = json.loads((ROOT / "data" / "functional_search_regression.json").read_text(encoding="utf-8"))


def _equipment(record):
    return SimpleNamespace(
        sku=record["sku"],
        category=record["category"],
        equipment_type=record["equipment_type"],
        specifications=record["specifications"],
    )


def _case(case_id):
    return next(case for case in CASES if case["query_id"] == case_id)


@pytest.mark.parametrize("case_id", ["FSEARCH-A", "FSEARCH-B", "FSEARCH-C", "FSEARCH-D", "FSEARCH-E"])
def test_functional_regression_dataset_covers_all_five_categories(case_id):
    case = _case(case_id)
    intent = infer_functional_intent(case["query"])
    assert intent is not None
    assert intent.kind == case["expected_intent"]
    assert intent.category.value == case["expected_category"]

    status_by_sku = {
        record["sku"]: assess_functional_compatibility(_equipment(record), intent).status
        for record in CATALOG
        if record["category"] == case["expected_category"]
    }
    assert {sku for sku, status in status_by_sku.items() if status == "confirmed"} == set(case["expected_fully_confirmed_skus"])
    assert {sku for sku, status in status_by_sku.items() if status == "review"} == set(case["expected_review_skus"])
    assert {sku for sku, status in status_by_sku.items() if status == "incompatible"} == set(case["expected_incompatible_skus"])


def test_pressure_query_prefers_pressure_sensor_and_rejects_flow_meters():
    case = _case("FSEARCH-B")
    intent = infer_functional_intent(case["query"])
    flow_meter = _equipment(next(row for row in CATALOG if row["sku"] == "TM-FLM-001"))
    pressure_sensor = _equipment(next(row for row in CATALOG if row["sku"] == "TM-SNS-013"))

    assert assess_functional_compatibility(pressure_sensor, intent).status == "confirmed"
    mismatch = assess_functional_compatibility(flow_meter, intent)
    assert mismatch.status == "incompatible"
    assert mismatch.checks[0].capability == "equipment_role"


def test_external_actuation_rejects_check_valve_and_keeps_other_designs_for_review():
    intent = infer_functional_intent(_case("FSEARCH-A")["query"])
    check_valve = _equipment(next(row for row in CATALOG if row["sku"] == "TM-VLV-012"))
    gate_valve = _equipment(next(row for row in CATALOG if row["sku"] == "TM-VLV-001"))

    assert assess_functional_compatibility(check_valve, intent).status == "incompatible"
    gate_result = assess_functional_compatibility(gate_valve, intent)
    assert gate_result.status == "review"
    assert any(check.capability == "external_actuation" and check.status == "review" for check in gate_result.checks)
    assert any(check.capability == "tight_shutoff" and check.status == "review" for check in gate_result.checks)


def test_manual_cabinet_and_telemetry_only_cabinet_are_not_suitable_for_automatic_control():
    intent = infer_functional_intent(_case("FSEARCH-C")["query"])
    manual = _equipment(next(row for row in CATALOG if row["sku"] == "TM-CAB-005"))
    telemetry = _equipment(next(row for row in CATALOG if row["sku"] == "TM-CAB-016"))
    automatic = _equipment(next(row for row in CATALOG if row["sku"] == "TM-CAB-001"))

    assert assess_functional_compatibility(manual, intent).status == "incompatible"
    assert assess_functional_compatibility(telemetry, intent).status == "incompatible"
    automatic_result = assess_functional_compatibility(automatic, intent)
    assert automatic_result.status == "review"
    assert {check.capability for check in automatic_result.checks if check.status == "review"} >= {
        "overload_protection", "alarms_and_dispatch"
    }


def test_absent_required_functional_fields_never_claim_compatibility():
    query = _case("FSEARCH-A")["query"]
    item = SimpleNamespace(category="valve", equipment_type="gate", specifications={})

    assessment = assess_functional_compatibility(item, infer_functional_intent(query))

    assert assessment.status == "review"
    assert all(check.status == "review" for check in assessment.checks)


def test_ambiguous_multi_function_query_does_not_force_a_category():
    assert infer_functional_intent("Измерять давление и расход жидкости в трубопроводе") is None


@pytest.mark.parametrize(("query", "expected"), [
    ("Нужно непрерывно снимать давление в сети и передавать значение диспетчеру.", "pressure_measurement"),
    ("По удалённой команде перекрывать и восстанавливать подачу воды.", "externally_controlled_valve"),
    ("Определять объём воды, проходящий по трубе за час.", "flow_measurement"),
    ("Поднять жидкость из резервуара и подать её в магистраль.", "liquid_transfer"),
    ("Автоматически управлять несколькими двигателями и передавать аварии диспетчеру.", "automatic_pump_control"),
])
def test_functional_intent_accepts_paraphrases_not_only_regression_text(query, expected):
    intent = infer_functional_intent(query)
    assert intent is not None
    assert intent.kind == expected


def test_query_hint_is_only_a_ranking_hint_and_is_not_added_for_manual_category():
    global_request = TenderMatchRequest(query=_case("FSEARCH-B")["query"], category=None)
    manual_request = TenderMatchRequest(query=_case("FSEARCH-B")["query"], category="sensor")

    global_text = tender_embedding_text(global_request)
    manual_text = tender_embedding_text(manual_request)

    assert "ranking hint only; no category filter" in global_text
    assert "category=sensor" in global_text
    assert "ranking hint only; no category filter" not in manual_text


def test_full_hard_filtered_pool_is_searched_before_global_functional_reranking():
    request = TenderMatchRequest(query=_case("FSEARCH-B")["query"], category=None, top_k=5)
    vector = [0.0] * 1536
    pool = _candidate_request(request, len(CATALOG))
    exact_statement = build_search_statement(pool.model_copy(update={"exact": True}), vector)
    hnsw_statement = build_search_statement(pool.model_copy(update={"exact": False}), vector)
    exact_sql = str(exact_statement.compile(dialect=postgresql.dialect()))
    hnsw_sql = str(hnsw_statement.compile(dialect=postgresql.dialect()))

    assert pool.top_k == 80
    assert exact_statement._limit_clause.value == hnsw_statement._limit_clause.value == 80
    assert "equipment.category" not in exact_sql[exact_sql.index("WHERE"):exact_sql.index("ORDER BY")]
    assert "equipment.category" not in hnsw_sql[hnsw_sql.index("WHERE"):hnsw_sql.index("ORDER BY")]
    assert "match_candidates AS MATERIALIZED" in exact_sql
    assert " <=> " in exact_sql and " <=> " in hnsw_sql
    assert "equipment.sku" in exact_sql and "equipment.sku" in hnsw_sql


def test_category_selected_search_keeps_existing_sql_filter():
    request = TenderMatchRequest(query="pump with required flow", category="pump")
    sql = str(build_search_statement(request, [0.0] * 1536).compile(dialect=postgresql.dialect()))
    where, order_by = sql.index("WHERE"), sql.index("ORDER BY")

    assert "equipment.category" in sql[where:order_by]
    assert infer_functional_intent(request.query) is None


def test_explicit_category_disables_inferred_global_category_intent():
    request = TenderMatchRequest(query=_case("FSEARCH-B")["query"], category="flow_meter")

    assert intent_for_request(request) is None


def test_existing_recall_dataset_stays_on_the_original_categorized_ranking_path():
    legacy = json.loads((ROOT / "data" / "evaluation_queries.json").read_text(encoding="utf-8"))
    assert len(legacy) == 20
    for case in legacy:
        request = TenderMatchRequest.model_validate({
            key: value for key, value in case.items()
            if key not in {"query_id", "rationale", "relevant_skus"}
        })
        assert request.category is not None
        assert intent_for_request(request) is None


@pytest.mark.parametrize("exact", [False, True], ids=["hnsw-query-path", "exact-query-path"])
def test_global_search_reranks_full_pool_and_does_not_return_flow_meters_for_pressure(exact):
    request = TenderMatchRequest(
        query=_case("FSEARCH-B")["query"], category=None, top_k=5, exact=exact
    )
    rows = []
    for index, record in enumerate(CATALOG):
        equipment = SimpleNamespace(
            id=index + 1,
            sku=record["sku"],
            category=record["category"],
            equipment_type=record["equipment_type"],
            model_name=record["model_name"],
            vendor=record["vendor"],
            description=record["description"],
            specifications=record["specifications"],
            embedding_model="text-embedding-3-small",
            created_at=datetime.now(UTC),
        )
        # Deliberately rank a flow meter above the pressure sensor before the
        # functional check. The pool must still contain the sensor.
        distance = 0.001 if record["sku"] == "TM-FLM-001" else 0.2 if record["sku"] == "TM-SNS-013" else 0.5 + index / 10000
        rows.append((equipment, distance))
    rows.sort(key=lambda row: (row[1], row[0].sku))

    class Result:
        def __init__(self, values=()):
            self.values = values

        def all(self):
            return self.values

    class SessionStub:
        def __init__(self):
            self.counts = iter((80, 0, 80, 0))

        def scalar(self, _statement):
            return next(self.counts)

        def execute(self, statement):
            return Result(rows if hasattr(statement, "selected_columns") else ())

    response = search_equipment(SessionStub(), request, [0.0] * 1536)

    assert response.functional_intent.category.value == "sensor"
    assert response.functional_intent.applied_as_category_filter is False
    assert [item.equipment.sku for item in response.items] == ["TM-SNS-013"]
    assert response.items[0].functional_status == "confirmed"
    assert response.excluded_count == 79
    assert response.excluded_items[0].equipment.sku == "TM-FLM-001"
    payload = response.model_dump(mode="json")
    assert payload["items"][0]["functional_checks"][0]["capability"] == "measured_parameter"
