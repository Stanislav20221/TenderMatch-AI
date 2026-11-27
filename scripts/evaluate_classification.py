"""Evaluate manually labeled classification examples; live modes need two explicit gates."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.schemas.classification import ClassificationLabel, ClassificationMode  # noqa: E402
from app.services.classification_evaluation import evaluate_run  # noqa: E402
from app.services.classification_prompt import PROMPT_VERSION, PROMPTS_BY_VERSION  # noqa: E402
from app.services.hybrid_classifier import combine_classifications  # noqa: E402
from app.services.llm_classifier import (  # noqa: E402
    LLMClassifier,
    LLMClassifierError,
    OpenAIChatCompletionClient,
)
from app.services.requirement_extraction import extract_requirements  # noqa: E402


DATA_PATH = ROOT / "data" / "classification_evaluation.json"
REPORT_PATH = ROOT / "reports" / "classification_quality_latest.json"


def _arguments() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=[mode.value for mode in ClassificationMode], default="rules")
    parser.add_argument(
        "--prompt-version",
        choices=tuple(PROMPTS_BY_VERSION),
        default=PROMPT_VERSION,
        help="Prompt version used for every live LLM request and cache match.",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        help="Labeled JSON evaluation set (relative paths are resolved from the workspace root).",
    )
    parser.add_argument(
        "--max-paid-calls",
        type=int,
        help="Maximum billable request attempts for this output/checkpoint, including resumed attempts.",
    )
    parser.add_argument(
        "--confirm-paid-api-calls",
        action="store_true",
        help="Required for LLM/hybrid runs; one paid API request is made per example.",
    )
    parser.add_argument("--limit", type=int, help="Evaluate the first N labeled cases (1–50).")
    parser.add_argument("--output", type=Path, default=REPORT_PATH)
    return parser.parse_args()


def _rule_label(text: str) -> ClassificationLabel:
    extracted = extract_requirements(text)
    return ClassificationLabel(
        category=extracted.category,
        equipment_type=extracted.equipment_type,
        ambiguous=not extracted.category_unambiguous
        or (extracted.category is not None and extracted.equipment_type is None),
        needs_review=extracted.category is None
        or not extracted.category_unambiguous
        or (extracted.category is not None and not extracted.equipment_type_unambiguous),
    )


def _evaluation_key(dataset_sha256: str, cases: list[dict[str, object]]) -> str:
    payload = {
        "dataset_sha256": dataset_sha256,
        "case_ids": [case["id"] for case in cases],
        "case_texts": [case["text"] for case in cases],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _load_previous_report(
    path: Path,
    evaluation_key: str,
    dataset_sha256: str,
    cases: list[dict[str, object]],
) -> dict[str, object]:
    if not path.exists():
        return {}
    try:
        report = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Refusing to overwrite unreadable report {path}: {exc}") from None
    if not isinstance(report, dict) or report.get("status") != "evaluated":
        raise SystemExit(f"Refusing to overwrite a non-evaluation file: {path}")
    if (
        report.get("evaluation_key") != evaluation_key
        or report.get("dataset_sha256") != dataset_sha256
        or report.get("case_ids") != [case["id"] for case in cases]
    ):
        raise SystemExit(
            f"Output report belongs to a different dataset or case selection: {path}. "
            "Choose a new --output path; existing reports are never replaced across datasets."
        )
    runs = report.get("runs")
    if not isinstance(runs, dict):
        raise SystemExit(f"Refusing to overwrite a report with invalid runs: {path}")
    return report


def _reusable_llm_predictions(
    report: dict[str, object],
    cases: list[dict[str, object]],
    model: str,
    prompt_version: str,
    dataset_sha256: str,
) -> list[ClassificationLabel] | None:
    expected_key = _evaluation_key(dataset_sha256, cases)
    if report.get("dataset_sha256") != dataset_sha256:
        return None
    if report.get("evaluation_key") != expected_key:
        return None
    if report.get("case_ids") != [case["id"] for case in cases]:
        return None
    runs = report.get("runs")
    llm_run = runs.get("llm") if isinstance(runs, dict) else None
    if not isinstance(llm_run, dict):
        return None
    if not isinstance(llm_run.get("model"), str) or not llm_run["model"]:
        return None
    if not isinstance(llm_run.get("prompt_version"), str) or not llm_run["prompt_version"]:
        return None
    if llm_run.get("model") != model:
        return None
    if llm_run.get("prompt_version") != prompt_version:
        return None
    rows = llm_run.get("per_case")
    if not isinstance(rows, list) or len(rows) != len(cases):
        return None
    predictions: list[ClassificationLabel] = []
    for case, row in zip(cases, rows, strict=True):
        if not isinstance(row, dict) or row.get("id") != case["id"] or row.get("text") != case["text"]:
            return None
        prediction = row.get("llm_prediction")
        if not isinstance(prediction, dict):
            return None
        try:
            predictions.append(ClassificationLabel.model_validate(prediction))
        except (ValueError, TypeError):
            return None
    return predictions


def _load_partial_llm_predictions(
    path: Path,
    evaluation_key: str,
    cases: list[dict[str, object]],
    model: str,
    prompt_version: str,
) -> tuple[dict[str, ClassificationLabel], int, dict[str, dict[str, int]]]:
    """Load successfully paid case results so an interrupted run can resume safely."""
    try:
        checkpoint = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}, 0, {}
    if not isinstance(checkpoint, dict) or any(
        checkpoint.get(field) != expected
        for field, expected in (
            ("status", "in_progress"),
            ("evaluation_key", evaluation_key),
            ("model", model),
            ("prompt_version", prompt_version),
        )
    ):
        return {}, 0, {}
    case_by_id = {case["id"]: case for case in cases}
    rows = checkpoint.get("case_results", checkpoint.get("completed_cases"))
    if not isinstance(rows, list):
        return {}, 0, {}
    predictions: dict[str, ClassificationLabel] = {}
    token_usage: dict[str, dict[str, int]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        case_id = row.get("id")
        case = case_by_id.get(case_id)
        if case is None or row.get("text") != case["text"]:
            continue
        usage = _clean_token_usage(row.get("token_usage"))
        if usage:
            token_usage[case_id] = usage
        try:
            prediction = ClassificationLabel.model_validate(row.get("prediction"))
        except (ValueError, TypeError):
            continue
        predictions[case_id] = prediction
    try:
        total_requests = max(0, int(checkpoint.get("openai_request_count", 0)))
    except (TypeError, ValueError):
        total_requests = len(predictions)
    return predictions, total_requests, token_usage


def _write_partial_checkpoint(
    path: Path,
    evaluation_key: str,
    model: str,
    prompt_version: str,
    cases: list[dict[str, object]],
    predictions: dict[str, ClassificationLabel],
    request_count: int,
    token_usage: dict[str, dict[str, int]] | None = None,
) -> None:
    case_by_id = {case["id"]: case for case in cases}
    checkpoint_ids = dict.fromkeys([*predictions, *(token_usage or {})])
    document = {
        "status": "in_progress",
        "evaluation_key": evaluation_key,
        "model": model,
        "prompt_version": prompt_version,
        "openai_request_count": request_count,
        "case_results": [
            {
                "id": case_id,
                "text": case_by_id[case_id]["text"],
                **({"prediction": predictions[case_id].model_dump(mode="json")} if case_id in predictions else {}),
                **({"token_usage": token_usage[case_id]} if token_usage and case_id in token_usage else {}),
            }
            for case_id in checkpoint_ids
            if case_id in case_by_id
        ],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_name(path.name + ".tmp")
    temporary_path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary_path.replace(path)


def _clean_token_usage(value: object) -> dict[str, int]:
    if not isinstance(value, dict):
        return {}
    return {
        key: item
        for key in ("prompt_tokens", "completion_tokens", "total_tokens")
        if isinstance((item := value.get(key)), int) and not isinstance(item, bool) and item >= 0
    }


def _merge_token_usage(existing: dict[str, int] | None, current: dict[str, int]) -> dict[str, int]:
    combined = dict(existing or {})
    for key, value in current.items():
        combined[key] = combined.get(key, 0) + value
    return combined


def _aggregate_token_usage(
    token_usage_by_case: dict[str, dict[str, int]],
    query_count: int,
) -> dict[str, int | bool] | None:
    if not token_usage_by_case:
        return None
    aggregate: dict[str, int | bool] = {
        key: sum(usage[key] for usage in token_usage_by_case.values() if key in usage)
        for key in ("prompt_tokens", "completion_tokens", "total_tokens")
        if any(key in usage for usage in token_usage_by_case.values())
    }
    aggregate["cases_with_usage"] = len(token_usage_by_case)
    aggregate["query_count"] = query_count
    aggregate["complete"] = len(token_usage_by_case) == query_count
    return aggregate


def main() -> int:
    args = _arguments()
    mode = ClassificationMode(args.mode)
    if args.limit is not None and not 1 <= args.limit <= 50:
        raise SystemExit("--limit must be between 1 and 50.")
    dataset_path = args.dataset or DATA_PATH
    if not dataset_path.is_absolute():
        dataset_path = ROOT / dataset_path
    dataset_path = dataset_path.resolve()
    try:
        dataset_bytes = dataset_path.read_bytes()
    except OSError as exc:
        raise SystemExit(f"Could not read evaluation dataset {dataset_path}: {exc}") from None
    dataset_fingerprint = hashlib.sha256(dataset_bytes).hexdigest()
    try:
        cases = json.loads(dataset_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Evaluation dataset is not valid UTF-8 JSON: {dataset_path} ({exc})") from None
    if not isinstance(cases, list) or not cases:
        raise SystemExit("Classification evaluation set is empty or invalid.")
    if args.limit is not None:
        cases = cases[:args.limit]
    paid_call_budget = (
        settings.llm_classification_max_calls_per_evaluation
        if args.max_paid_calls is None
        else args.max_paid_calls
    )
    if not 1 <= paid_call_budget <= settings.llm_classification_max_calls_per_evaluation:
        raise SystemExit(
            "--max-paid-calls must be between 1 and the configured maximum calls per evaluation."
        )
    if len(cases) > paid_call_budget:
        raise SystemExit("Evaluation set exceeds --max-paid-calls.")

    evaluation_key = _evaluation_key(dataset_fingerprint, cases)
    previous = _load_previous_report(args.output, evaluation_key, dataset_fingerprint, cases)
    runs_value = previous.get("runs", {})
    previous_runs = dict(runs_value) if isinstance(runs_value, dict) else {}
    saved_llm_run = previous_runs.get("llm")
    if not isinstance(saved_llm_run, dict):
        saved_llm_run = {}
    # Reuse is intentionally exact: model, prompt, complete dataset fingerprint,
    # case order, IDs, and request texts must all match the selected run.
    cached_llm = _reusable_llm_predictions(
        previous,
        cases,
        settings.llm_classification_model,
        args.prompt_version,
        dataset_fingerprint,
    )
    has_saved_llm = isinstance(previous_runs.get("llm"), dict)
    if mode is not ClassificationMode.RULES and has_saved_llm and cached_llm is None:
        raise SystemExit(
            "Output already contains LLM predictions for a different model/prompt or "
            "with mismatched case text. Choose a separate --output path; predictions "
            "from another run are never reused or replaced."
        )
    checkpoint_path = args.output.with_name(args.output.name + ".partial")
    partial_llm, partial_request_count, partial_token_usage = _load_partial_llm_predictions(
        checkpoint_path, evaluation_key, cases, settings.llm_classification_model, args.prompt_version
    )
    if cached_llm is not None:
        available_llm = {case["id"]: label for case, label in zip(cases, cached_llm, strict=True)}
    else:
        available_llm = partial_llm
    reused_complete_run = cached_llm is not None
    reused_llm = mode is not ClassificationMode.RULES and len(available_llm) == len(cases)
    reused_prediction_count = len(available_llm) if mode is not ClassificationMode.RULES else 0
    missing_case_count = sum(case["id"] not in available_llm for case in cases)
    if (
        mode is not ClassificationMode.RULES
        and cached_llm is None
        and partial_request_count + missing_case_count > paid_call_budget
    ):
        raise SystemExit(
            "Resuming this evaluation would exceed --max-paid-calls because previous "
            "request attempts are included in the budget. Increase the budget only "
            "after reviewing the partial checkpoint, or use a separate output path."
        )
    if mode is not ClassificationMode.RULES and missing_case_count:
        if not args.confirm_paid_api_calls:
            raise SystemExit("LLM/hybrid evaluation requires --confirm-paid-api-calls.")
        if not settings.llm_classification_enabled:
            raise SystemExit("LLM classification is disabled; set LLM_CLASSIFICATION_ENABLED=true first.")
        key = settings.openai_api_key.get_secret_value().strip() if settings.openai_api_key else ""
        if not key:
            raise SystemExit("OPENAI_API_KEY is not configured.")
        classifier = LLMClassifier(
            OpenAIChatCompletionClient(
                key,
                settings.llm_classification_model,
                settings.llm_classification_timeout_seconds,
                settings.llm_classification_max_output_tokens,
            ),
            settings.llm_classification_model,
            prompt_version=args.prompt_version,
        )
    else:
        classifier = None

    predictions: list[dict[str, object]] = []
    llm_predictions: list[ClassificationLabel] = []
    rows: list[dict[str, object]] = []
    token_usage_by_case = {} if cached_llm is not None else dict(partial_token_usage)
    interval = 60 / max(1, settings.llm_classification_max_calls_per_minute)
    api_calls_this_execution = 0
    total_llm_request_count = partial_request_count if cached_llm is None else 0
    last_live_call_at: float | None = None
    for index, case in enumerate(cases):
        rule = _rule_label(case["text"])
        prediction_source = "rules"
        hybrid_conflicts = []
        if mode is ClassificationMode.RULES:
            prediction = rule
        else:
            if case["id"] in available_llm:
                llm = available_llm[case["id"]]
            else:
                if last_live_call_at is not None:
                    time.sleep(max(0.0, interval - (time.monotonic() - last_live_call_at)))
                # Record the attempt before network I/O: a timeout or interrupted
                # process may still have reached the provider and be billable.
                api_calls_this_execution += 1
                total_llm_request_count += 1
                _write_partial_checkpoint(
                    checkpoint_path,
                    evaluation_key,
                    settings.llm_classification_model,
                    args.prompt_version,
                    cases,
                    available_llm,
                    total_llm_request_count,
                    token_usage_by_case,
                )
                try:
                    assert classifier is not None
                    llm = classifier.classify(case["text"])
                except LLMClassifierError as exc:
                    usage = _clean_token_usage(exc.token_usage or getattr(classifier, "last_token_usage", None))
                    if usage:
                        token_usage_by_case[case["id"]] = _merge_token_usage(
                            token_usage_by_case.get(case["id"]), usage
                        )
                        _write_partial_checkpoint(
                            checkpoint_path,
                            evaluation_key,
                            settings.llm_classification_model,
                            args.prompt_version,
                            cases,
                            available_llm,
                            total_llm_request_count,
                            token_usage_by_case,
                        )
                    raise SystemExit(f"Evaluation stopped at {case['id']}: {exc}") from None
                last_live_call_at = time.monotonic()
                available_llm[case["id"]] = llm
                usage = _clean_token_usage(getattr(classifier, "last_token_usage", None))
                if usage:
                    token_usage_by_case[case["id"]] = _merge_token_usage(
                        token_usage_by_case.get(case["id"]), usage
                    )
                _write_partial_checkpoint(
                    checkpoint_path,
                    evaluation_key,
                    settings.llm_classification_model,
                    args.prompt_version,
                    cases,
                    available_llm,
                    total_llm_request_count,
                    token_usage_by_case,
                )
            llm_predictions.append(llm)
            if mode is ClassificationMode.LLM:
                prediction = llm
                prediction_source = "llm"
            else:
                prediction, hybrid_conflicts, prediction_source = combine_classifications(rule, llm)
        dumped = prediction.model_dump(mode="json")
        predictions.append(dumped)
        row = {
            "id": case["id"],
            "text": case["text"],
            "gold_category": case["gold_category"],
            "gold_type": case["gold_type"],
            "predicted_category": dumped["category"],
            "predicted_type": dumped["equipment_type"],
            "needs_review": dumped["needs_review"],
            "source": prediction_source,
        }
        if mode is not ClassificationMode.RULES:
            row["rule_prediction"] = rule.model_dump(mode="json")
            row["llm_prediction"] = llm_predictions[-1].model_dump(mode="json")
        if mode is ClassificationMode.HYBRID:
            row["conflicts"] = [item.model_dump(mode="json") for item in hybrid_conflicts]
        rows.append(row)

    run = {
        "completed_at": datetime.now(UTC).isoformat(),
        "model": classifier.model if classifier else (
            saved_llm_run.get("model") if reused_complete_run
            else settings.llm_classification_model if reused_llm else None
        ),
        "prompt_version": classifier.prompt_version if classifier else (
            saved_llm_run.get("prompt_version") if reused_complete_run
            else args.prompt_version if reused_llm else None
        ),
        # A Hybrid run consumes the LLM run's outputs; it makes no additional
        # requests of its own. The report-level counter records actual calls.
        "openai_request_count": api_calls_this_execution if mode is ClassificationMode.LLM else 0,
        "new_openai_request_count": api_calls_this_execution if mode is ClassificationMode.LLM else 0,
        "max_paid_calls": paid_call_budget if mode is not ClassificationMode.RULES else 0,
        "reused_llm_predictions": reused_complete_run,
        "reused_llm_prediction_count": reused_prediction_count,
        "llm_prediction_source": (
            "reused_completed_run" if cached_llm is not None and reused_llm
            else "resumed_checkpoint" if partial_llm and reused_llm
            else "partial_checkpoint_plus_live_calls" if partial_llm and classifier is not None
            else "same_execution_llm_run" if mode is ClassificationMode.HYBRID and classifier is not None
            else "live_calls" if classifier is not None
            else None
        ),
        "metrics": evaluate_run(cases, predictions),
        "per_case": rows,
    }

    if classifier is not None or (reused_llm and cached_llm is None):
        # Preserve the paid model output as a reusable, independently measured LLM run.
        llm_rows = []
        complete_llm_predictions = [available_llm[case["id"]] for case in cases]
        for case, label in zip(cases, complete_llm_predictions, strict=True):
            item = label.model_dump(mode="json")
            llm_rows.append({
                "id": case["id"],
                "text": case["text"],
                "gold_category": case["gold_category"],
                "gold_type": case["gold_type"],
                "predicted_category": item["category"],
                "predicted_type": item["equipment_type"],
                "needs_review": item["needs_review"],
                "llm_prediction": item,
                **({"token_usage": token_usage_by_case[case["id"]]} if case["id"] in token_usage_by_case else {}),
            })
        llm_model = classifier.model if classifier is not None else settings.llm_classification_model
        llm_prompt_version = classifier.prompt_version if classifier is not None else args.prompt_version
        previous_runs["llm"] = {
            "completed_at": run["completed_at"],
            "model": llm_model,
            "prompt_version": llm_prompt_version,
            "openai_request_count": total_llm_request_count,
            "new_openai_request_count": api_calls_this_execution,
            "reused_llm_predictions": False,
            "reused_llm_prediction_count": reused_prediction_count,
            "token_usage": _aggregate_token_usage(token_usage_by_case, len(cases)),
            "metrics": evaluate_run(cases, [item.model_dump(mode="json") for item in complete_llm_predictions]),
            "per_case": llm_rows,
        }
    if mode is ClassificationMode.LLM:
        # The dedicated LLM run above includes predictions recovered from a
        # checkpoint and must not be replaced by this invocation's partial count.
        if "llm" not in previous_runs:
            previous_runs["llm"] = run
    else:
        previous_runs[mode.value] = run
    report = {
        "status": "evaluated",
        "created_at": datetime.now(UTC).isoformat(),
        "dataset": (
            dataset_path.relative_to(ROOT).as_posix()
            if dataset_path.is_relative_to(ROOT)
            else dataset_path.as_posix()
        ),
        "dataset_sha256": dataset_fingerprint,
        "evaluation_key": evaluation_key,
        "case_ids": [case["id"] for case in cases],
        "dataset_is_independently_labeled": True,
        "query_count": len(cases),
        "last_execution_openai_request_count": api_calls_this_execution,
        "runs": previous_runs,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if checkpoint_path.exists():
        checkpoint_path.unlink()
    print(json.dumps({
        "recorded_mode": mode.value,
        "query_count": len(cases),
        "openai_request_count": api_calls_this_execution,
        "max_paid_calls": run["max_paid_calls"],
        "reused_llm_predictions": reused_complete_run,
        "reused_llm_prediction_count": reused_prediction_count,
        "llm_prediction_source": run["llm_prediction_source"],
        "available_real_runs": sorted(previous_runs),
        "metrics": run["metrics"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
