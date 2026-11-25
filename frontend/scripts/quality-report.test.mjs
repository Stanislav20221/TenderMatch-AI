import assert from "node:assert/strict";
import test from "node:test";
import { ApiError } from "../lib/api.ts";
import {
  buildQualityQueryDetails,
  describeQualityApiError,
  formatQualityDecimal,
  formatQualityPercent,
  getMissingReferenceSkus,
  getQualityQueryStatus,
  getTechnicalCandidateRange,
  qualityResultsDiffer,
  toggleExpandedQueryId,
} from "../lib/quality-report.ts";

function makeQuery(overrides = {}) {
  return {
    query_id: "Q-01",
    query: "Насос для чистой воды, Q от 5 м³/ч",
    category: "pump",
    equipment_type: "centrifugal",
    requirements: { flow: { type: "number", unit: "м³/ч", operator: "gte", value: 5 } },
    rationale: "Подходит по параметрам заявки.",
    reference_skus: ["P-100", "P-200"],
    found_skus: { exact: ["P-100", "P-200"], hnsw: ["P-100", "P-200"] },
    unknown_found_skus: { exact: [], hnsw: [] },
    exact_eligible_count: 2,
    hnsw_eligible_count: 2,
    exact_unknown_candidate_count: 0,
    hnsw_unknown_candidate_count: 0,
    query_embedding_sha256: "hash",
    exact_hnsw_query_embedding_identical: true,
    hnsw_only_skus: [],
    exact_only_skus: [],
    metrics: {
      "exact_recall@1": 0.5, "exact_recall@3": 1, "exact_recall@5": 1,
      "hnsw_recall@1": 0.5, "hnsw_recall@3": 1, "hnsw_recall@5": 1,
      exact_mrr: 0.75, hnsw_mrr: 0.75,
      "hnsw_exact_overlap@5": 1,
      exact_technical_top5_fill: 1, hnsw_technical_top5_fill: 1,
      exact_embedding_coverage: 1, hnsw_embedding_coverage: 1,
      exact_empty_result_correct: null, hnsw_empty_result_correct: null,
    },
    errors_and_causes: [],
    ...overrides,
  };
}

test("missing quality metrics stay unavailable instead of rendering as zero", () => {
  assert.equal(formatQualityPercent(null), "Не измерено");
  assert.equal(formatQualityPercent(undefined), "Не измерено");
  assert.equal(formatQualityDecimal(null), "Не измерено");
  assert.equal(formatQualityPercent(1).replace(/\s/g, ""), "100%");
});

test("query detail helpers report missed labels and technical candidate bounds", () => {
  const query = makeQuery({ found_skus: { exact: ["P-100"], hnsw: ["P-100", "P-200"] }, exact_eligible_count: 2 });
  assert.deepEqual(getMissingReferenceSkus(query, "exact"), ["P-200"]);
  assert.deepEqual(getMissingReferenceSkus(query, "hnsw"), []);
  assert.deepEqual(getTechnicalCandidateRange([
    query,
    { ...query, exact_eligible_count: 1 },
    { ...query, exact_eligible_count: 3 },
  ]), { min: 1, max: 3 });
  assert.equal(getTechnicalCandidateRange([]), null);
});

test("detail expansion state toggles the selected query and prepares full detail blocks", () => {
  const query = makeQuery({
    unknown_found_skus: { exact: ["P-300"], hnsw: [] },
    exact_unknown_candidate_count: 1,
    errors_and_causes: [{ code: "gold_sku_missing_exact", sku: "P-200", reason: "Не найдено в top-5." }],
  });
  const expanded = toggleExpandedQueryId([], query.query_id);
  assert.deepEqual(expanded, ["Q-01"]);
  assert.deepEqual(toggleExpandedQueryId(expanded, query.query_id), []);

  const details = buildQualityQueryDetails(query);
  assert.equal(details.query, query.query);
  assert.equal(details.category, "pump");
  assert.equal(details.equipmentType, "centrifugal");
  assert.equal(details.requirements[0][1].operator, "gte");
  assert.deepEqual(details.referenceSkus, ["P-100", "P-200"]);
  assert.deepEqual(details.exactSkus, ["P-100", "P-200"]);
  assert.deepEqual(details.unknownExactSkus, ["P-300"]);
  assert.deepEqual(details.missingExactSkus, []);
  assert.equal(details.errors[0].sku, "P-200");
  assert.equal(getQualityQueryStatus(query), "issues");
});

test("empty detail values remain explicit and do not fabricate unavailable metrics", () => {
  const query = makeQuery({ query: "Заявка без разобранных параметров", requirements: {}, reference_skus: [], found_skus: { exact: [], hnsw: [] } });
  const details = buildQualityQueryDetails(query);
  assert.deepEqual(details.requirements, []);
  assert.deepEqual(details.referenceSkus, []);
  assert.deepEqual(details.exactSkus, []);
  assert.equal(formatQualityPercent(query.metrics["exact_recall@1"]).replace(/\s/g, ""), "50%");
  assert.equal(formatQualityPercent(null), "Не измерено");
});

test("Exact/HNSW ranking and metric differences are detected for the overview", () => {
  const equal = makeQuery();
  assert.equal(qualityResultsDiffer(equal), false);
  assert.equal(getQualityQueryStatus(equal), "ok");

  const reordered = makeQuery({ found_skus: { exact: ["P-100", "P-200"], hnsw: ["P-200", "P-100"] } });
  assert.equal(qualityResultsDiffer(reordered), true);
  assert.equal(getQualityQueryStatus(reordered), "different");

  const metricDiffers = makeQuery({ metrics: { ...makeQuery().metrics, "hnsw_recall@1": 0 } });
  assert.equal(qualityResultsDiffer(metricDiffers), true);
});

test("quality endpoint absence and invalid reports have separate user states", () => {
  assert.equal(describeQualityApiError(new ApiError(404, "missing")).title, "Оценка пока не выполнялась");
  assert.equal(describeQualityApiError(new ApiError(503, "invalid")).title, "Отчёт оценки недоступен");
});
