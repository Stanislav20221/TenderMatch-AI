from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictFloat, StrictInt, StrictStr, model_validator

from app.schemas.specifications import EquipmentCategory

Score = float | None
RequirementValue = StrictStr | StrictInt | StrictFloat | StrictBool


class QualityModel(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class QualityEmbedding(QualityModel):
    model: str
    dimensions: int = Field(gt=0)
    query_vector_count: int = Field(ge=0)
    api_request_count: int = Field(ge=0)
    exact_hnsw_use_identical_query_vectors: bool


class QualityCatalog(QualityModel):
    item_count: int = Field(ge=0)
    current_model_embedding_count: int = Field(ge=0)
    embedding_model: str
    embedding_dimensions: int = Field(gt=0)
    embedding_dimension_mismatch_skus: list[str]
    snapshot_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class QualitySummaryMetrics(QualityModel):
    exact_recall_1: Score = Field(alias="exact_recall@1", ge=0, le=1)
    exact_recall_3: Score = Field(alias="exact_recall@3", ge=0, le=1)
    exact_recall_5: Score = Field(alias="exact_recall@5", ge=0, le=1)
    hnsw_recall_1: Score = Field(alias="hnsw_recall@1", ge=0, le=1)
    hnsw_recall_3: Score = Field(alias="hnsw_recall@3", ge=0, le=1)
    hnsw_recall_5: Score = Field(alias="hnsw_recall@5", ge=0, le=1)
    exact_mrr: Score = Field(ge=0, le=1)
    hnsw_mrr: Score = Field(ge=0, le=1)
    hnsw_exact_overlap_5: Score = Field(alias="hnsw_exact_overlap@5", ge=0, le=1)
    exact_empty_result_accuracy: Score = Field(ge=0, le=1)
    hnsw_empty_result_accuracy: Score = Field(ge=0, le=1)
    exact_technical_top5_fill: Score = Field(ge=0, le=1)
    hnsw_technical_top5_fill: Score = Field(ge=0, le=1)
    exact_embedding_coverage: Score = Field(ge=0, le=1)
    hnsw_embedding_coverage: Score = Field(ge=0, le=1)


class QualityQueryMetrics(QualityModel):
    exact_recall_1: Score = Field(alias="exact_recall@1", ge=0, le=1)
    exact_recall_3: Score = Field(alias="exact_recall@3", ge=0, le=1)
    exact_recall_5: Score = Field(alias="exact_recall@5", ge=0, le=1)
    hnsw_recall_1: Score = Field(alias="hnsw_recall@1", ge=0, le=1)
    hnsw_recall_3: Score = Field(alias="hnsw_recall@3", ge=0, le=1)
    hnsw_recall_5: Score = Field(alias="hnsw_recall@5", ge=0, le=1)
    exact_mrr: Score = Field(ge=0, le=1)
    hnsw_mrr: Score = Field(ge=0, le=1)
    hnsw_exact_overlap_5: Score = Field(alias="hnsw_exact_overlap@5", ge=0, le=1)
    exact_empty_result_correct: bool | None
    hnsw_empty_result_correct: bool | None
    exact_technical_top5_fill: Score = Field(ge=0, le=1)
    hnsw_technical_top5_fill: Score = Field(ge=0, le=1)
    exact_embedding_coverage: Score = Field(ge=0, le=1)
    hnsw_embedding_coverage: Score = Field(ge=0, le=1)


class QualityRequirement(QualityModel):
    type: Literal["number", "integer", "text", "boolean"]
    unit: str | None
    operator: Literal["eq", "gte", "lte", "between"]
    value: RequirementValue
    upper_value: RequirementValue | None = None


class QualityFoundSkus(QualityModel):
    exact: list[str]
    hnsw: list[str]


class QualityError(QualityModel):
    code: str
    mode: str | None = None
    sku: str | None = None
    skus: str | None = None
    reason: str


class QualityQuery(QualityModel):
    query_id: str
    query: str
    category: EquipmentCategory | None
    equipment_type: str | None
    requirements: dict[str, QualityRequirement]
    rationale: str
    reference_skus: list[str]
    found_skus: QualityFoundSkus
    unknown_found_skus: QualityFoundSkus
    exact_eligible_count: int = Field(ge=0)
    hnsw_eligible_count: int = Field(ge=0)
    exact_unknown_candidate_count: int = Field(ge=0)
    hnsw_unknown_candidate_count: int = Field(ge=0)
    query_embedding_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    exact_hnsw_query_embedding_identical: bool
    hnsw_only_skus: list[str]
    exact_only_skus: list[str]
    metrics: QualityQueryMetrics
    errors_and_causes: list[QualityError]


class SearchQualityReport(QualityModel):
    status: Literal["evaluated"]
    generated_at: datetime
    reference_label_notice: str
    embedding: QualityEmbedding
    dataset_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    catalog: QualityCatalog
    query_count: int = Field(ge=1)
    positive_query_count: int = Field(ge=0)
    empty_reference_query_count: int = Field(ge=0)
    mean_metrics: QualitySummaryMetrics
    metric_definitions: dict[str, str]
    per_query: list[QualityQuery]

    @model_validator(mode="after")
    def validate_report_counts(self):
        if self.query_count != len(self.per_query):
            raise ValueError("query_count must match per_query length")
        if self.embedding.query_vector_count != self.query_count:
            raise ValueError("query_vector_count must match query_count")
        positive = sum(bool(query.reference_skus) for query in self.per_query)
        if self.positive_query_count != positive:
            raise ValueError("positive_query_count does not match reference labels")
        if self.empty_reference_query_count != self.query_count - positive:
            raise ValueError("empty_reference_query_count does not match reference labels")
        if len({query.query_id for query in self.per_query}) != self.query_count:
            raise ValueError("query IDs must be unique")
        if self.catalog.current_model_embedding_count > self.catalog.item_count:
            raise ValueError("current model embedding count cannot exceed catalog size")
        if self.embedding.model != self.catalog.embedding_model:
            raise ValueError("query and catalog embedding models must match")
        if self.embedding.dimensions != self.catalog.embedding_dimensions:
            raise ValueError("query and catalog embedding dimensions must match")
        return self
