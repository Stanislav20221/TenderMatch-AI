import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text

from app.config import settings
from app.db.session import SessionLocal
from app.models import Equipment
from app.schemas.matching import TenderMatchRequest
from app.services.compatibility import classify_compatibility
from app.services.embedding_provider import (
    EMBEDDING_DIMENSIONS,
    EMBEDDING_MODEL_NAME,
    OpenAIEmbeddingProvider,
)
from app.services.embedding_text import tender_embedding_text
from app.services.evaluation import (
    embedding_coverage,
    empty_result_accuracy,
    empty_result_correct,
    exact_top_k_overlap,
    recall_at_1_3_5,
    reciprocal_rank,
    technical_top_k_fill,
)
from app.services.matching import search_equipment

DEFAULT_EVALUATION_OUTPUT = Path("reports/search_quality_latest.json")
DEFAULT_AUDIT_OUTPUT = Path("reports/search_quality_reference_audit.json")


def parse_cases(records: Any) -> list[dict[str, Any]]:
    if not isinstance(records, list) or not records:
        raise ValueError("dataset must contain a non-empty JSON array")

    cases = []
    seen_ids: set[str] = set()
    request_fields = set(TenderMatchRequest.model_fields)
    for index, raw in enumerate(records):
        if not isinstance(raw, dict):
            raise ValueError(f"dataset item {index} must be an object")
        query_id = raw.get("query_id", f"case-{index + 1:02d}")
        if not isinstance(query_id, str) or not query_id.strip() or query_id in seen_ids:
            raise ValueError(f"dataset item {index} needs a unique non-empty query_id")
        seen_ids.add(query_id)

        relevant_skus = raw.get("relevant_skus")
        if (
            not isinstance(relevant_skus, list)
            or not all(isinstance(sku, str) and sku.strip() for sku in relevant_skus)
            or len(relevant_skus) != len(set(relevant_skus))
        ):
            raise ValueError(f"dataset item {index} needs a relevant_skus string array without duplicates")
        rationale = raw.get("rationale")
        if not isinstance(rationale, str) or not rationale.strip():
            raise ValueError(f"dataset item {index} needs a non-empty rationale")

        request_data = {key: raw[key] for key in request_fields if key in raw}
        request_data["top_k"] = 5
        request_data["exact"] = False
        request = TenderMatchRequest.model_validate(request_data)
        cases.append(
            {
                "query_id": query_id,
                "request": request,
                "relevant_skus": list(relevant_skus),
                "rationale": rationale.strip(),
            }
        )
    return cases


def load_cases(dataset: Path) -> list[dict[str, Any]]:
    return parse_cases(json.loads(dataset.read_text(encoding="utf-8")))


def read_catalog_read_only() -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Read catalog and vector readiness in a PostgreSQL read-only transaction."""
    statement = select(
        Equipment.sku,
        Equipment.category,
        Equipment.equipment_type,
        Equipment.specifications,
        Equipment.embedding.is_not(None).label("has_embedding"),
        Equipment.embedding_model,
        func.vector_dims(Equipment.embedding).label("embedding_dimensions"),
    )
    with SessionLocal() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        session.execute(text("SET LOCAL statement_timeout = '15s'"))
        rows = session.execute(statement).all()
        session.rollback()

    catalog = {
        row.sku: {
            "category": row.category,
            "equipment_type": row.equipment_type,
            "specifications": row.specifications,
            "has_embedding": bool(row.has_embedding),
            "embedding_model": row.embedding_model,
            "embedding_dimensions": row.embedding_dimensions,
        }
        for row in rows
    }
    current_model_count = sum(
        row["has_embedding"]
        and row["embedding_model"] == EMBEDDING_MODEL_NAME
        and row["embedding_dimensions"] == EMBEDDING_DIMENSIONS
        for row in catalog.values()
    )
    bad_dimensions = sorted(
        sku
        for sku, row in catalog.items()
        if row["has_embedding"] and row["embedding_dimensions"] != EMBEDDING_DIMENSIONS
    )
    snapshot_payload = [
        {
            "sku": sku,
            "category": row["category"],
            "equipment_type": row["equipment_type"],
            "specifications": row["specifications"],
            "has_current_embedding": (
                row["has_embedding"]
                and row["embedding_model"] == EMBEDDING_MODEL_NAME
                and row["embedding_dimensions"] == EMBEDDING_DIMENSIONS
            ),
        }
        for sku, row in sorted(catalog.items())
    ]
    snapshot_digest = hashlib.sha256(
        json.dumps(snapshot_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    metadata = {
        "item_count": len(catalog),
        "current_model_embedding_count": current_model_count,
        "embedding_model": EMBEDDING_MODEL_NAME,
        "embedding_dimensions": EMBEDDING_DIMENSIONS,
        "embedding_dimension_mismatch_skus": bad_dimensions,
        "snapshot_sha256": snapshot_digest,
    }
    return catalog, metadata


def audit_cases(cases: list[dict[str, Any]], catalog: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    """Check independent reference labels against current catalog facts, not search output."""
    issues: list[dict[str, str]] = []
    for case in cases:
        request: TenderMatchRequest = case["request"]
        for sku in case["relevant_skus"]:
            row = catalog.get(sku)
            if row is None:
                issues.append({"query_id": case["query_id"], "sku": sku, "reason": "SKU отсутствует в текущем каталоге"})
                continue
            if request.category is not None and row["category"] != request.category.value:
                issues.append({"query_id": case["query_id"], "sku": sku, "reason": "категория SKU не совпадает с запросом"})
            if request.equipment_type is not None and row["equipment_type"] != request.equipment_type:
                issues.append({"query_id": case["query_id"], "sku": sku, "reason": "тип SKU не совпадает с запросом"})
            compatibility = classify_compatibility(row["specifications"], request.requirements)
            if compatibility.status != "confirmed":
                issues.append(
                    {
                        "query_id": case["query_id"],
                        "sku": sku,
                        "reason": (
                            f"обязательные характеристики не подтверждены: {compatibility.status}; "
                            f"несовместимые={compatibility.incompatible_requirements}; "
                            f"неизвестные={compatibility.unknown_requirements}"
                        ),
                    }
                )
            if not (
                row["has_embedding"]
                and row["embedding_model"] == EMBEDDING_MODEL_NAME
                and row["embedding_dimensions"] == EMBEDDING_DIMENSIONS
            ):
                issues.append(
                    {
                        "query_id": case["query_id"],
                        "sku": sku,
                        "reason": f"нет embedding модели {EMBEDDING_MODEL_NAME} размерности {EMBEDDING_DIMENSIONS}",
                    }
                )
    return issues


def vector_sha256(vector: list[float]) -> str:
    normalized = json.dumps(vector, separators=(",", ":"), allow_nan=False).encode("ascii")
    return hashlib.sha256(normalized).hexdigest()


def embed_query_batch(provider, cases: list[dict[str, Any]]) -> list[list[float]]:
    """Request all query vectors in one batch so each query is embedded once per run."""
    query_texts = [tender_embedding_text(case["request"]) for case in cases]
    vectors = provider.embed(query_texts)
    if len(vectors) != len(cases):
        raise ValueError("Embedding provider returned an unexpected vector count")
    return vectors


def search_both_modes(
    request: TenderMatchRequest,
    query_embedding: list[float],
    *,
    session_factory=SessionLocal,
    search_fn=search_equipment,
):
    """Run both ranking modes with the exact same query vector in read-only transactions."""
    results = {}
    with session_factory() as session:
        session.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        for mode, exact in (("exact", True), ("hnsw", False)):
            if not exact:
                # Exact mode disables these locally; restore them before the HNSW query.
                session.execute(text("SET LOCAL enable_indexscan = on"))
                session.execute(text("SET LOCAL enable_bitmapscan = on"))
            result = search_fn(session, request.model_copy(update={"exact": exact}), query_embedding)
            results[mode] = result
        session.rollback()
    return results


def _sku_errors(
    relevant_skus: list[str],
    exact_skus: list[str],
    hnsw_skus: list[str],
    catalog: dict[str, dict[str, Any]],
    exact_unknown_skus: list[str] | None = None,
    hnsw_unknown_skus: list[str] | None = None,
) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    exact_unknown_skus = exact_unknown_skus or []
    hnsw_unknown_skus = hnsw_unknown_skus or []
    exact_set = set(exact_skus)
    hnsw_set = set(hnsw_skus)
    relevant_set = set(relevant_skus)

    if not relevant_set:
        for mode, found in (("exact", exact_skus), ("hnsw", hnsw_skus)):
            if found:
                errors.append(
                    {
                        "code": "unexpected_non_empty_result",
                        "mode": mode,
                        "skus": ", ".join(found),
                        "reason": "эталон не содержит релевантных SKU, но поиск вернул подтверждённые позиции; нужна проверка ложного совпадения или полноты разметки",
                    }
                )
        for mode, found in (("exact", exact_unknown_skus), ("hnsw", hnsw_unknown_skus)):
            if found:
                errors.append(
                    {
                        "code": "unverified_candidates_for_empty_reference",
                        "mode": mode,
                        "skus": ", ".join(found),
                        "reason": "эталон пуст, но поиск вернул позиции с неизвестными обязательными характеристиками; пустая выдача не подтверждена и требуется ручная проверка",
                    }
                )
    else:
        for sku in sorted(relevant_set - exact_set):
            row = catalog.get(sku, {})
            ready = (
                row.get("has_embedding")
                and row.get("embedding_model") == EMBEDDING_MODEL_NAME
                and row.get("embedding_dimensions") == EMBEDDING_DIMENSIONS
            )
            reason = (
                "эталонный SKU не имеет embedding активной модели/размерности"
                if not ready
                else "SKU прошёл каталоговую проверку, но отсутствует в точном Top-5: проверьте rank cutoff и экспертную релевантность"
            )
            errors.append({"code": "gold_sku_missing_exact", "mode": "exact", "sku": sku, "reason": reason})
        for sku in sorted(relevant_set - hnsw_set):
            row = catalog.get(sku, {})
            ready = (
                row.get("has_embedding")
                and row.get("embedding_model") == EMBEDDING_MODEL_NAME
                and row.get("embedding_dimensions") == EMBEDDING_DIMENSIONS
            )
            if sku in exact_set:
                reason = "SKU входит в exact Top-5, но не вошёл в HNSW Top-5: расхождение приближённого поиска"
            elif not ready:
                reason = "эталонный SKU не имеет embedding активной модели/размерности"
            else:
                reason = "SKU не вошёл ни в exact, ни в HNSW Top-5; проверьте порог Top-5 и полноту эталонной разметки"
            errors.append({"code": "gold_sku_missing_hnsw", "mode": "hnsw", "sku": sku, "reason": reason})

    for mode, found in (("exact", exact_set), ("hnsw", hnsw_set)):
        for sku in sorted(found - relevant_set):
            errors.append(
                {
                    "code": "unlabeled_returned_sku",
                    "mode": mode,
                    "sku": sku,
                    "reason": "SKU отсутствует в предварительной эталонной разметке; это может быть неполнота эталона, а не подтверждённая ошибка поиска — требуется экспертная оценка",
                }
            )

    for sku in sorted(exact_set - hnsw_set):
        errors.append(
            {
                "code": "hnsw_omitted_exact_result",
                "mode": "hnsw",
                "sku": sku,
                "reason": "SKU входит в exact Top-5 и отсутствует в HNSW Top-5",
            }
        )
    for sku in sorted(hnsw_set - exact_set):
        errors.append(
            {
                "code": "hnsw_extra_result",
                "mode": "hnsw",
                "sku": sku,
                "reason": "SKU входит в HNSW Top-5 и отсутствует в exact Top-5",
            }
        )
    return errors


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def build_evaluation_report(
    cases: list[dict[str, Any]],
    paired_results: list[dict[str, Any]],
    embedding_hashes: list[str],
    catalog: dict[str, dict[str, Any]],
    catalog_metadata: dict[str, Any],
    dataset_sha256: str,
) -> dict[str, Any]:
    positive_scores: dict[str, list[float]] = {}
    all_scores: dict[str, list[float]] = {}
    exact_empty: list[bool | None] = []
    hnsw_empty: list[bool | None] = []
    per_query = []

    for case, paired, embedding_hash in zip(cases, paired_results, embedding_hashes, strict=True):
        request: TenderMatchRequest = case["request"]
        relevant_skus = case["relevant_skus"]
        exact_result = paired["exact"]
        hnsw_result = paired["hnsw"]
        exact_skus = [item.equipment.sku for item in exact_result.items]
        hnsw_skus = [item.equipment.sku for item in hnsw_result.items]
        exact_unknown_skus = [item.equipment.sku for item in exact_result.unknown_items]
        hnsw_unknown_skus = [item.equipment.sku for item in hnsw_result.unknown_items]
        exact_recall = recall_at_1_3_5(exact_skus, relevant_skus) if relevant_skus else None
        hnsw_recall = recall_at_1_3_5(hnsw_skus, relevant_skus) if relevant_skus else None
        exact_mrr = reciprocal_rank(exact_skus, relevant_skus) if relevant_skus else None
        hnsw_mrr = reciprocal_rank(hnsw_skus, relevant_skus) if relevant_skus else None
        exact_overlap = exact_top_k_overlap(hnsw_skus, exact_skus, request.top_k)
        exact_empty_correct = empty_result_correct(exact_skus + exact_unknown_skus, relevant_skus)
        hnsw_empty_correct = empty_result_correct(hnsw_skus + hnsw_unknown_skus, relevant_skus)
        exact_empty.append(exact_empty_correct)
        hnsw_empty.append(hnsw_empty_correct)

        metrics = {
            "exact_recall@1": exact_recall["recall@1"] if exact_recall else None,
            "exact_recall@3": exact_recall["recall@3"] if exact_recall else None,
            "exact_recall@5": exact_recall["recall@5"] if exact_recall else None,
            "hnsw_recall@1": hnsw_recall["recall@1"] if hnsw_recall else None,
            "hnsw_recall@3": hnsw_recall["recall@3"] if hnsw_recall else None,
            "hnsw_recall@5": hnsw_recall["recall@5"] if hnsw_recall else None,
            "exact_mrr": exact_mrr,
            "hnsw_mrr": hnsw_mrr,
            "hnsw_exact_overlap@5": exact_overlap,
            "exact_empty_result_correct": exact_empty_correct,
            "hnsw_empty_result_correct": hnsw_empty_correct,
            "exact_technical_top5_fill": technical_top_k_fill(
                len(exact_skus), exact_result.eligible_count, request.top_k
            ),
            "hnsw_technical_top5_fill": technical_top_k_fill(
                len(hnsw_skus), hnsw_result.eligible_count, request.top_k
            ),
            "exact_embedding_coverage": embedding_coverage(
                exact_result.eligible_count, exact_result.embedded_eligible_count
            ),
            "hnsw_embedding_coverage": embedding_coverage(
                hnsw_result.eligible_count, hnsw_result.embedded_eligible_count
            ),
        }
        for name, value in metrics.items():
            if value is None or name.endswith("_empty_result_correct"):
                continue
            destination = positive_scores if name.endswith("mrr") or "recall@" in name else all_scores
            destination.setdefault(name, []).append(value)

        per_query.append(
            {
                "query_id": case["query_id"],
                "query": request.query,
                "category": request.category.value if request.category else None,
                "equipment_type": request.equipment_type,
                "requirements": {
                    key: requirement.model_dump(mode="json")
                    for key, requirement in request.requirements.items()
                },
                "rationale": case["rationale"],
                "reference_skus": relevant_skus,
                "found_skus": {"exact": exact_skus, "hnsw": hnsw_skus},
                "unknown_found_skus": {"exact": exact_unknown_skus, "hnsw": hnsw_unknown_skus},
                "exact_eligible_count": exact_result.eligible_count,
                "hnsw_eligible_count": hnsw_result.eligible_count,
                "exact_unknown_candidate_count": exact_result.unknown_candidate_count,
                "hnsw_unknown_candidate_count": hnsw_result.unknown_candidate_count,
                "query_embedding_sha256": embedding_hash,
                "exact_hnsw_query_embedding_identical": True,
                "hnsw_only_skus": sorted(set(hnsw_skus) - set(exact_skus)),
                "exact_only_skus": sorted(set(exact_skus) - set(hnsw_skus)),
                "metrics": metrics,
                "errors_and_causes": _sku_errors(
                    relevant_skus,
                    exact_skus,
                    hnsw_skus,
                    catalog,
                    exact_unknown_skus,
                    hnsw_unknown_skus,
                ),
            }
        )

    query_count = len(cases)
    positive_query_count = sum(bool(case["relevant_skus"]) for case in cases)
    empty_query_count = query_count - positive_query_count
    means = {name: _mean(values) for name, values in {**all_scores, **positive_scores}.items()}
    means["exact_empty_result_accuracy"] = empty_result_accuracy(exact_empty)
    means["hnsw_empty_result_accuracy"] = empty_result_accuracy(hnsw_empty)
    return {
        "status": "evaluated",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "reference_label_notice": "Синтетическая эталонная разметка предварительная и требует экспертной проверки; она независима от выдачи поискового алгоритма.",
        "embedding": {
            "model": EMBEDDING_MODEL_NAME,
            "dimensions": EMBEDDING_DIMENSIONS,
            "query_vector_count": query_count,
            "api_request_count": 1 if query_count else 0,
            "exact_hnsw_use_identical_query_vectors": True,
        },
        "dataset_sha256": dataset_sha256,
        "catalog": catalog_metadata,
        "query_count": query_count,
        "positive_query_count": positive_query_count,
        "empty_reference_query_count": empty_query_count,
        "mean_metrics": means,
        "metric_definitions": {
            "recall": "macro average over queries with at least one reference SKU; empty-reference queries are excluded",
            "mrr": "macro average reciprocal rank over queries with at least one reference SKU; empty-reference queries are excluded",
            "empty_result_accuracy": "fraction of empty-reference queries for which both confirmed and unknown result lists were empty; null if there are no such queries",
            "hnsw_exact_overlap@5": "intersection of HNSW Top-5 and exact Top-5 divided by exact Top-5 size; both empty lists score 1, one empty list scores 0",
            "technical_top5_fill": "returned confirmed results / min(5, technically eligible catalog rows)",
        },
        "per_query": per_query,
    }


def build_reference_audit_report(
    cases: list[dict[str, Any]],
    catalog_metadata: dict[str, Any],
    issues: list[dict[str, str]],
    dataset_sha256: str,
) -> dict[str, Any]:
    return {
        "status": "reference_audit_only_not_evaluated" if not issues else "reference_audit_failed_not_evaluated",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "search_performed": False,
        "openai_requests_performed": 0,
        "reference_label_notice": "Синтетическая эталонная разметка предварительная и требует экспертной проверки; эталоны не создавались из поисковой выдачи.",
        "dataset_sha256": dataset_sha256,
        "catalog": catalog_metadata,
        "query_count": len(cases),
        "reference_issue_count": len(issues),
        "reference_issues": issues,
        "paid_evaluation_plan": {
            "query_vectors": len(cases),
            "embedding_api_requests": 1 if cases else 0,
            "estimated_input_tokens": "about 1,000-2,000; tokenization has not been run locally",
            "estimated_cost_usd": "$0.00002-$0.00004 at $0.02 per 1M input tokens",
        },
        "per_query": [
            {
                "query_id": case["query_id"],
                "query": case["request"].query,
                "category": case["request"].category.value if case["request"].category else None,
                "equipment_type": case["request"].equipment_type,
                "requirements": {
                    key: requirement.model_dump(mode="json")
                    for key, requirement in case["request"].requirements.items()
                },
                "reference_skus": case["relevant_skus"],
                "found_skus": {"exact": None, "hnsw": None},
                "evaluation_status": "not_run",
                "errors_and_causes": [
                    issue
                    for issue in issues
                    if issue["query_id"] == case["query_id"]
                ],
            }
            for case in cases
        ],
    }


def write_report(output: Path, report: dict[str, Any]) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(output.suffix + ".tmp")
    temporary.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary.replace(output)


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate labeled tender requests with exact PostgreSQL and HNSW search")
    parser.add_argument(
        "dataset",
        type=Path,
        help="JSON array with query_id, request fields, rationale, and relevant_skus (an empty array is a negative case)",
    )
    parser.add_argument(
        "--confirm-paid-api-calls",
        action="store_true",
        help="required confirmation before sending evaluation query texts to OpenAI Embeddings",
    )
    parser.add_argument("--audit-only", action="store_true", help="validate labels against the live catalog without embeddings or search")
    parser.add_argument("--output", type=Path, help="JSON report path")
    args = parser.parse_args()

    if not args.audit_only and not args.confirm_paid_api_calls:
        parser.error("Evaluation sends billable query embeddings; pass --confirm-paid-api-calls to proceed")

    try:
        cases = load_cases(args.dataset)
        catalog, catalog_metadata = read_catalog_read_only()
    except Exception as exc:
        parser.error(f"Could not load evaluation inputs or read catalog: {type(exc).__name__}")
    issues = audit_cases(cases, catalog)
    dataset_sha256 = hashlib.sha256(args.dataset.read_bytes()).hexdigest()
    if args.audit_only:
        output = args.output or DEFAULT_AUDIT_OUTPUT
        report = build_reference_audit_report(cases, catalog_metadata, issues, dataset_sha256)
        write_report(output, report)
        print(
            json.dumps(
                {
                    "status": report["status"],
                    "queries": len(cases),
                    "reference_issues": len(issues),
                    "openai_requests": 0,
                    "report": str(output),
                },
                ensure_ascii=False,
            )
        )
        if issues:
            raise SystemExit(1)
        return

    if issues:
        output = args.output or DEFAULT_AUDIT_OUTPUT
        report = build_reference_audit_report(cases, catalog_metadata, issues, dataset_sha256)
        write_report(output, report)
        parser.error(f"Reference audit found {len(issues)} catalog/label issue(s); no embeddings requested; details: {output}")

    if settings.openai_api_key is None or not settings.openai_api_key.get_secret_value().strip():
        parser.error("Set OPENAI_API_KEY before evaluating query embeddings")

    provider = OpenAIEmbeddingProvider(settings.openai_api_key.get_secret_value())
    try:
        query_embeddings = embed_query_batch(provider, cases)
    except Exception as exc:
        parser.error(f"Could not create query embeddings: {type(exc).__name__}")

    paired_results = []
    embedding_hashes = []
    for case, query_embedding in zip(cases, query_embeddings, strict=True):
        paired_results.append(search_both_modes(case["request"], query_embedding))
        embedding_hashes.append(vector_sha256(query_embedding))

    output = args.output or DEFAULT_EVALUATION_OUTPUT
    report = build_evaluation_report(
        cases,
        paired_results,
        embedding_hashes,
        catalog,
        catalog_metadata,
        dataset_sha256,
    )
    write_report(output, report)
    print(
        json.dumps(
            {
                "status": report["status"],
                "queries": report["query_count"],
                "positive_queries": report["positive_query_count"],
                "empty_queries": report["empty_reference_query_count"],
                "report": str(output),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
