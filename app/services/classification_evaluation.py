"""Metrics for independently labeled classification runs."""

from __future__ import annotations

from typing import Any


UNKNOWN = "__unknown__"


def _label(value: str | None) -> str:
    return value if value is not None else UNKNOWN


def classification_metrics(gold: list[str | None], predicted: list[str | None]) -> dict[str, Any]:
    if len(gold) != len(predicted):
        raise ValueError("gold and predicted arrays must have equal length")
    if not gold:
        raise ValueError("at least one evaluation example is required")
    gold_labels = [_label(value) for value in gold]
    predicted_labels = [_label(value) for value in predicted]
    labels = sorted(set(gold_labels) | set(predicted_labels))
    matrix: dict[str, dict[str, int]] = {
        actual: {guess: 0 for guess in labels} for actual in labels
    }
    for actual, guess in zip(gold_labels, predicted_labels, strict=True):
        matrix[actual][guess] += 1
    per_class: dict[str, dict[str, float | int]] = {}
    f1_values: list[float] = []
    truth_classes = sorted(set(gold_labels))
    for name in labels:
        tp = matrix[name][name]
        fp = sum(matrix[actual][name] for actual in labels if actual != name)
        fn = sum(matrix[name][guess] for guess in labels if guess != name)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
        support = sum(matrix[name].values())
        per_class[name] = {
            "precision": round(precision, 6),
            "recall": round(recall, 6),
            "f1": round(f1, 6),
            "support": support,
        }
        if name in truth_classes:
            f1_values.append(f1)
    correct = sum(actual == guess for actual, guess in zip(gold_labels, predicted_labels, strict=True))
    return {
        "accuracy": round(correct / len(gold_labels), 6),
        "precision_macro": round(
            sum(per_class[name]["precision"] for name in truth_classes) / len(truth_classes), 6
        ),
        "recall_macro": round(
            sum(per_class[name]["recall"] for name in truth_classes) / len(truth_classes), 6
        ),
        "macro_f1": round(sum(f1_values) / len(f1_values), 6),
        "abstention_rate": round(predicted_labels.count(UNKNOWN) / len(gold_labels), 6),
        "confusion_matrix": {"labels": labels, "rows": matrix},
        "per_class": per_class,
    }


def evaluate_run(cases: list[dict[str, Any]], predictions: list[dict[str, Any]]) -> dict[str, Any]:
    if len(cases) != len(predictions):
        raise ValueError("one prediction is required for every case")
    category_scores = classification_metrics(
        [case["gold_category"] for case in cases],
        [prediction.get("category") for prediction in predictions],
    )
    gold_types = [
        f"{case['gold_category']}:{case['gold_type']}"
        if case["gold_category"] and case["gold_type"]
        else None
        for case in cases
    ]
    predicted_types = [
        f"{prediction['category']}:{prediction['equipment_type']}"
        if prediction.get("category") and prediction.get("equipment_type")
        else None
        for prediction in predictions
    ]
    type_scores = classification_metrics(gold_types, predicted_types)
    expected_review = [str(bool(case.get("needs_review"))).lower() for case in cases]
    predicted_review = [str(bool(item.get("needs_review"))).lower() for item in predictions]
    review_scores = classification_metrics(expected_review, predicted_review)
    return {
        "category": category_scores,
        "equipment_type": type_scores,
        "needs_review": review_scores,
        "needs_review_fraction": round(
            sum(bool(item.get("needs_review")) for item in predictions) / len(predictions), 6
        ) if predictions else 0.0,
        "query_count": len(cases),
    }
