"""Compare two independently evaluated classifier reports without calling an API."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def _read_report(path: Path) -> dict[str, Any]:
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Could not read a valid evaluation report: {path}") from exc
    if not isinstance(report, dict) or report.get("status") != "evaluated":
        raise ValueError(f"Report is not an evaluated result: {path}")
    return report


def _run_rows(report: dict[str, Any], mode: str) -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    runs = report.get("runs")
    run = runs.get(mode) if isinstance(runs, dict) else None
    rows = run.get("per_case") if isinstance(run, dict) else None
    if not isinstance(run, dict) or not isinstance(rows, list):
        raise ValueError(f"Report does not contain a per-case {mode!r} run")
    indexed = {row.get("id"): row for row in rows if isinstance(row, dict) and isinstance(row.get("id"), str)}
    if len(indexed) != len(rows) or not indexed:
        raise ValueError(f"Report contains invalid or duplicate {mode!r} case IDs")
    return run, indexed


def _prediction(row: dict[str, Any]) -> tuple[str | None, str | None, bool]:
    value = row.get("llm_prediction")
    if not isinstance(value, dict):
        value = row
    category = value.get("category", value.get("predicted_category"))
    equipment_type = value.get("equipment_type", value.get("predicted_type"))
    needs_review = value.get("needs_review")
    if needs_review is None:
        needs_review = row.get("needs_review", False)
    if category is not None and not isinstance(category, str):
        raise ValueError("Report contains an invalid predicted category")
    if equipment_type is not None and not isinstance(equipment_type, str):
        raise ValueError("Report contains an invalid predicted equipment type")
    return category, equipment_type, bool(needs_review)


def compare_reports(baseline: dict[str, Any], candidate: dict[str, Any], mode: str = "llm") -> dict[str, Any]:
    """Compare predictions only when both reports share the same cases and gold labels."""
    if baseline.get("dataset_sha256") != candidate.get("dataset_sha256"):
        raise ValueError("Reports use different labeled datasets")
    if baseline.get("case_ids") != candidate.get("case_ids"):
        raise ValueError("Reports evaluate different case IDs or order")
    baseline_run, old_rows = _run_rows(baseline, mode)
    candidate_run, new_rows = _run_rows(candidate, mode)
    if old_rows.keys() != new_rows.keys():
        raise ValueError("Reports contain different per-case results")

    details = []
    changed_count = 0
    newly_correct = 0
    newly_incorrect = 0
    for case_id in old_rows:
        old = old_rows[case_id]
        new = new_rows[case_id]
        if old.get("text") != new.get("text") or (
            old.get("gold_category"), old.get("gold_type")
        ) != (
            new.get("gold_category"), new.get("gold_type")
        ):
            raise ValueError(f"Gold case {case_id} changed between reports")
        old_category, old_type, old_review = _prediction(old)
        new_category, new_type, new_review = _prediction(new)
        old_correct = (old_category, old_type) == (old.get("gold_category"), old.get("gold_type"))
        new_correct = (new_category, new_type) == (new.get("gold_category"), new.get("gold_type"))
        changed = (old_category, old_type, old_review) != (new_category, new_type, new_review)
        changed_count += int(changed)
        newly_correct += int(not old_correct and new_correct)
        newly_incorrect += int(old_correct and not new_correct)
        details.append({
            "id": case_id,
            "gold_category": old.get("gold_category"),
            "gold_type": old.get("gold_type"),
            "baseline": {"category": old_category, "equipment_type": old_type, "needs_review": old_review},
            "candidate": {"category": new_category, "equipment_type": new_type, "needs_review": new_review},
            "changed": changed,
            "baseline_correct": old_correct,
            "candidate_correct": new_correct,
        })

    return {
        "status": "compared",
        "mode": mode,
        "query_count": len(details),
        "baseline": {
            "model": baseline_run.get("model"),
            "prompt_version": baseline_run.get("prompt_version"),
            "metrics": baseline_run.get("metrics"),
        },
        "candidate": {
            "model": candidate_run.get("model"),
            "prompt_version": candidate_run.get("prompt_version"),
            "metrics": candidate_run.get("metrics"),
        },
        "changed_prediction_count": changed_count,
        "newly_correct_count": newly_correct,
        "newly_incorrect_count": newly_incorrect,
        "per_case": details,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--candidate", type=Path, required=True)
    parser.add_argument("--mode", choices=("llm", "hybrid", "rules"), default="llm")
    parser.add_argument(
        "--output",
        type=Path,
        help="Write a UTF-8 JSON comparison report to a new path; existing files are never overwritten.",
    )
    args = parser.parse_args()
    result = compare_reports(_read_report(args.baseline), _read_report(args.candidate), args.mode)
    serialized = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output is None:
        print(serialized, end="")
    else:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        try:
            with args.output.open("x", encoding="utf-8", newline="\n") as output:
                output.write(serialized)
        except FileExistsError:
            raise SystemExit(f"Refusing to overwrite existing comparison report: {args.output}") from None
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
