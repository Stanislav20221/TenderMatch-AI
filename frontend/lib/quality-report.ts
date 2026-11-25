import { ApiError, describeApiError } from "./api.ts";
import type { EquipmentCategory } from "./contracts";

export type QualityScore = number | null;

export type QualityMetricValues = {
  "exact_recall@1": QualityScore;
  "exact_recall@3": QualityScore;
  "exact_recall@5": QualityScore;
  "hnsw_recall@1": QualityScore;
  "hnsw_recall@3": QualityScore;
  "hnsw_recall@5": QualityScore;
  exact_mrr: QualityScore;
  hnsw_mrr: QualityScore;
  "hnsw_exact_overlap@5": QualityScore;
  exact_technical_top5_fill: QualityScore;
  hnsw_technical_top5_fill: QualityScore;
  exact_embedding_coverage: QualityScore;
  hnsw_embedding_coverage: QualityScore;
};

export type QualitySummaryMetrics = QualityMetricValues & {
  exact_empty_result_accuracy: QualityScore;
  hnsw_empty_result_accuracy: QualityScore;
};

export type QualityRequirement = {
  type: "number" | "integer" | "text" | "boolean";
  unit: string | null;
  operator: "eq" | "gte" | "lte" | "between";
  value: string | number | boolean;
  upper_value?: string | number | boolean | null;
};

export type QualityError = {
  code: string;
  mode?: string | null;
  sku?: string | null;
  skus?: string | null;
  reason: string;
};

export type QualityQuery = {
  query_id: string;
  query: string;
  category: EquipmentCategory | null;
  equipment_type: string | null;
  requirements: Record<string, QualityRequirement>;
  rationale: string;
  reference_skus: string[];
  found_skus: { exact: string[]; hnsw: string[] };
  unknown_found_skus: { exact: string[]; hnsw: string[] };
  exact_eligible_count: number;
  hnsw_eligible_count: number;
  exact_unknown_candidate_count: number;
  hnsw_unknown_candidate_count: number;
  query_embedding_sha256: string;
  exact_hnsw_query_embedding_identical: boolean;
  hnsw_only_skus: string[];
  exact_only_skus: string[];
  metrics: QualityMetricValues & {
    exact_empty_result_correct: boolean | null;
    hnsw_empty_result_correct: boolean | null;
  };
  errors_and_causes: QualityError[];
};

export type QualityReport = {
  status: "evaluated";
  generated_at: string;
  reference_label_notice: string;
  embedding: {
    model: string;
    dimensions: number;
    query_vector_count: number;
    api_request_count: number;
    exact_hnsw_use_identical_query_vectors: boolean;
  };
  dataset_sha256: string;
  catalog: {
    item_count: number;
    current_model_embedding_count: number;
    embedding_model: string;
    embedding_dimensions: number;
    embedding_dimension_mismatch_skus: string[];
    snapshot_sha256: string;
  };
  query_count: number;
  positive_query_count: number;
  empty_reference_query_count: number;
  mean_metrics: QualitySummaryMetrics;
  metric_definitions: Record<string, string>;
  per_query: QualityQuery[];
};

export type QualityMode = "exact" | "hnsw";

export function formatQualityPercent(value: QualityScore | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Не измерено";
  return value.toLocaleString("ru-RU", { style: "percent", maximumFractionDigits: 1 });
}

export function formatQualityDecimal(value: QualityScore | undefined): string {
  if (value === null || value === undefined || !Number.isFinite(value)) return "Не измерено";
  return value.toLocaleString("ru-RU", { minimumFractionDigits: 3, maximumFractionDigits: 3 });
}

export function qualityValuesDiffer(exact: QualityScore, hnsw: QualityScore): boolean {
  return exact !== hnsw;
}

export function getMissingReferenceSkus(query: QualityQuery, mode: QualityMode): string[] {
  const found = new Set(query.found_skus[mode]);
  return query.reference_skus.filter((sku) => !found.has(sku));
}

export function qualityResultsDiffer(query: QualityQuery): boolean {
  const rankingsDiffer = query.found_skus.exact.length !== query.found_skus.hnsw.length
    || query.found_skus.exact.some((sku, index) => sku !== query.found_skus.hnsw[index]);
  const recallDiffers = (["recall@1", "recall@3", "recall@5"] as const).some((key) =>
    query.metrics[`exact_${key}`] !== query.metrics[`hnsw_${key}`]
  );
  return rankingsDiffer || recallDiffers
    || query.metrics.exact_mrr !== query.metrics.hnsw_mrr
    || query.exact_only_skus.length > 0 || query.hnsw_only_skus.length > 0;
}

export function getQualityQueryStatus(query: QualityQuery): "different" | "issues" | "ok" {
  if (qualityResultsDiffer(query)) return "different";
  if (query.errors_and_causes.length > 0
    || getMissingReferenceSkus(query, "exact").length > 0
    || getMissingReferenceSkus(query, "hnsw").length > 0
    || query.unknown_found_skus.exact.length > 0 || query.unknown_found_skus.hnsw.length > 0
    || query.exact_unknown_candidate_count > 0 || query.hnsw_unknown_candidate_count > 0) return "issues";
  return "ok";
}

export function toggleExpandedQueryId(expandedIds: string[], queryId: string): string[] {
  return expandedIds.includes(queryId)
    ? expandedIds.filter((id) => id !== queryId)
    : [...expandedIds, queryId];
}

export function buildQualityQueryDetails(query: QualityQuery) {
  return {
    query: query.query,
    category: query.category,
    equipmentType: query.equipment_type,
    requirements: Object.entries(query.requirements),
    referenceSkus: query.reference_skus,
    exactSkus: query.found_skus.exact,
    hnswSkus: query.found_skus.hnsw,
    unknownExactSkus: query.unknown_found_skus.exact,
    unknownHnswSkus: query.unknown_found_skus.hnsw,
    missingExactSkus: getMissingReferenceSkus(query, "exact"),
    missingHnswSkus: getMissingReferenceSkus(query, "hnsw"),
    errors: query.errors_and_causes,
  };
}

export function getTechnicalCandidateRange(queries: QualityQuery[]): { min: number; max: number } | null {
  if (queries.length === 0) return null;
  const counts = queries.map((query) => query.exact_eligible_count);
  return { min: Math.min(...counts), max: Math.max(...counts) };
}

export function describeQualityApiError(error: unknown): { title: string; description: string } {
  if (error instanceof ApiError && error.status === 404) {
    return {
      title: "Оценка пока не выполнялась",
      description: "Backend не нашёл сохранённый JSON-отчёт завершённой оценки.",
    };
  }
  if (error instanceof ApiError && error.status === 503) {
    return {
      title: "Отчёт оценки недоступен",
      description: "Файл отсутствует, повреждён или не прошёл проверку структуры. Проверьте reports/search_quality_latest.json.",
    };
  }
  return describeApiError(error);
}
