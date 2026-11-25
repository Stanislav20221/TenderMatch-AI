import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
import scripts.evaluate_recall as evaluate_recall_script

from app.schemas.matching import TenderMatchRequest
from app.services.compatibility import classify_compatibility
from app.services.evaluation import (
    empty_result_accuracy,
    empty_result_correct,
    exact_top_k_overlap,
    embedding_coverage,
    recall_at_1_3_5,
    reciprocal_rank,
    technical_top_k_fill,
)
from scripts.evaluate_recall import build_evaluation_report, embed_query_batch, parse_cases, search_both_modes


def test_recall_mrr_and_hnsw_overlap() -> None:
    ranked = ["A", "B", "C", "D", "E"]
    relevant = {"C", "E"}
    assert recall_at_1_3_5(ranked, relevant) == {
        "recall@1": 0.0,
        "recall@3": 0.5,
        "recall@5": 1.0,
    }
    assert reciprocal_rank(ranked, relevant) == pytest.approx(1 / 3)
    assert exact_top_k_overlap(["A", "C"], ["A", "B", "C"], k=3) == pytest.approx(2 / 3)
    assert exact_top_k_overlap([], [], k=5) == 1.0
    assert exact_top_k_overlap(["A"], [], k=5) == 0.0


def test_empty_relevance_is_scored_separately_from_recall_and_mrr() -> None:
    assert empty_result_correct([], []) is True
    assert empty_result_correct(["A"], []) is False
    assert empty_result_correct([], ["A"]) is None
    assert empty_result_accuracy([True, False, None]) == 0.5
    assert empty_result_accuracy([None]) is None


def test_technical_fill_reports_underfilled_filtered_searches() -> None:
    assert technical_top_k_fill(5, 9, 5) == 1.0
    assert technical_top_k_fill(3, 9, 5) == pytest.approx(0.6)
    assert technical_top_k_fill(2, 2, 5) == 1.0
    assert embedding_coverage(8, 4) == 0.5


def test_curated_reference_queries_are_complete_and_match_the_stated_constraints() -> None:
    root = Path(__file__).resolve().parents[1]
    cases = json.loads((root / "data" / "evaluation_queries.json").read_text(encoding="utf-8"))
    catalog = json.loads((root / "data" / "catalog.json").read_text(encoding="utf-8"))
    assert len(cases) >= 20
    assert len({case["query_id"] for case in cases}) == len(cases)

    for case in cases:
        values = {
            key: value
            for key, value in case.items()
            if key not in {"query_id", "rationale", "relevant_skus"}
        }
        request = TenderMatchRequest.model_validate(values)
        assert case["rationale"].strip()
        eligible_skus = {
            row["sku"]
            for row in catalog
            if row["category"] == request.category.value
            and row["equipment_type"] == request.equipment_type
            and classify_compatibility(row["specifications"], request.requirements).status == "confirmed"
        }
        assert set(case["relevant_skus"]) <= eligible_skus, case["query_id"]


def test_sensor_reference_wording_matches_upper_range_operators() -> None:
    root = Path(__file__).resolve().parents[1]
    cases = json.loads((root / "data" / "evaluation_queries.json").read_text(encoding="utf-8"))
    by_id = {case["query_id"]: case for case in cases}
    for query_id, value in (("TMQ-013", 10), ("TMQ-014", 8), ("TMQ-016", 90)):
        case = by_id[query_id]
        requirement = case["requirements"]["range_max"]
        assert requirement["operator"] == "gte"
        assert requirement["value"] == value
        assert "верхним пределом измерения не менее" in case["query"]


def test_evaluator_accepts_empty_reference_sku_array() -> None:
    cases = parse_cases(
        [{
            "query_id": "EMPTY-001",
            "query": "Запрос без допустимых позиций",
            "category": "pump",
            "equipment_type": "centrifugal",
            "requirements": {},
            "relevant_skus": [],
            "rationale": "Отрицательный контроль выдачи.",
        }]
    )
    assert cases[0]["relevant_skus"] == []


def test_exact_and_hnsw_receive_the_identical_query_vector_object() -> None:
    observed = []
    vector = [0.25, -0.5]

    class SessionStub:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def execute(self, _statement):
            return None

        def rollback(self):
            return None

    request = TenderMatchRequest(query="насос", category="pump", top_k=5)

    def search_stub(_session, mode_request, query_vector):
        observed.append((mode_request.exact, query_vector))
        return "exact" if mode_request.exact else "hnsw"

    results = search_both_modes(request, vector, session_factory=SessionStub, search_fn=search_stub)
    assert results == {"exact": "exact", "hnsw": "hnsw"}
    assert [exact for exact, _ in observed] == [True, False]
    assert observed[0][1] is vector
    assert observed[1][1] is vector


def test_query_embeddings_are_requested_once_as_a_batch_without_changing_gold_labels() -> None:
    cases = [
        {
            "query_id": "TMQ-001",
            "request": TenderMatchRequest(query="насос", category="pump", top_k=5),
            "relevant_skus": ["TM-PMP-009"],
            "rationale": "Кураторская метка.",
        }
    ]
    before = list(cases[0]["relevant_skus"])

    class ProviderStub:
        calls = []

        def embed(self, texts):
            self.calls.append(list(texts))
            return [[0.0, 1.0]]

    provider = ProviderStub()
    vectors = embed_query_batch(provider, cases)
    assert len(provider.calls) == 1
    assert len(provider.calls[0]) == 1
    assert len(vectors) == 1
    assert cases[0]["relevant_skus"] == before


def test_report_includes_per_query_skus_errors_and_empty_correctness() -> None:
    positive = {
        "query_id": "POS-001",
        "request": TenderMatchRequest(query="насос", category="pump", top_k=5),
        "relevant_skus": ["A"],
        "rationale": "Релевантная позиция.",
    }
    negative = {
        "query_id": "NEG-001",
        "request": TenderMatchRequest(query="нет позиций", category="pump", top_k=5),
        "relevant_skus": [],
        "rationale": "Отрицательный контроль.",
    }

    def result(skus, eligible=1, unknown_skus=()):
        return SimpleNamespace(
            items=[SimpleNamespace(equipment=SimpleNamespace(sku=sku)) for sku in skus],
            unknown_items=[SimpleNamespace(equipment=SimpleNamespace(sku=sku)) for sku in unknown_skus],
            eligible_count=eligible,
            embedded_eligible_count=eligible,
            unknown_candidate_count=0,
        )

    report = build_evaluation_report(
        [positive, negative],
        [
            {"exact": result(["A"]), "hnsw": result([])},
            {"exact": result([], 0), "hnsw": result(["B"], 0)},
        ],
        ["hash-a", "hash-b"],
        {},
        {"item_count": 80},
        "dataset-hash",
    )
    assert report["positive_query_count"] == 1
    assert report["empty_reference_query_count"] == 1
    assert report["mean_metrics"]["exact_recall@5"] == 1.0
    assert report["mean_metrics"]["hnsw_recall@5"] == 0.0
    assert report["mean_metrics"]["exact_empty_result_accuracy"] == 1.0
    assert report["mean_metrics"]["hnsw_empty_result_accuracy"] == 0.0
    assert report["per_query"][0]["reference_skus"] == ["A"]
    assert report["per_query"][0]["found_skus"] == {"exact": ["A"], "hnsw": []}
    assert report["per_query"][0]["errors_and_causes"][0]["code"] == "gold_sku_missing_hnsw"
    assert report["per_query"][1]["metrics"]["exact_recall@5"] is None
    assert report["per_query"][1]["errors_and_causes"][0]["code"] == "unexpected_non_empty_result"


def test_empty_result_score_counts_unknown_candidates_as_non_empty_output() -> None:
    case = {
        "query_id": "NEG-002",
        "request": TenderMatchRequest(query="нет позиций", category="pump", top_k=5),
        "relevant_skus": [],
        "rationale": "Отрицательный контроль.",
    }

    def result(unknown_skus=()):
        return SimpleNamespace(
            items=[],
            unknown_items=[SimpleNamespace(equipment=SimpleNamespace(sku=sku)) for sku in unknown_skus],
            eligible_count=0,
            embedded_eligible_count=0,
            unknown_candidate_count=len(unknown_skus),
        )

    report = build_evaluation_report(
        [case],
        [{"exact": result(["U-1"]), "hnsw": result()}],
        ["same-query-vector"],
        {},
        {"item_count": 80},
        "dataset-hash",
    )
    assert report["mean_metrics"]["exact_empty_result_accuracy"] == 0.0
    assert report["mean_metrics"]["hnsw_empty_result_accuracy"] == 1.0
    assert report["per_query"][0]["unknown_found_skus"]["exact"] == ["U-1"]
    assert report["per_query"][0]["errors_and_causes"][0]["code"] == "unverified_candidates_for_empty_reference"


def test_evaluation_cli_requires_paid_call_confirmation_before_reading_dataset(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["evaluate_recall", "missing-dataset.json"])

    with pytest.raises(SystemExit) as error:
        evaluate_recall_script.main()

    assert error.value.code == 2
