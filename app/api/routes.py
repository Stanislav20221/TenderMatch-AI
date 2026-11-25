from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.config import settings
from app.db.session import get_session
from app.models import Equipment
from app.schemas.equipment import CatalogStats, EquipmentPage, EquipmentRead
from app.schemas.matching import TenderMatchRequest, TenderMatchResponse
from app.schemas.quality import SearchQualityReport
from app.schemas.requirements_extraction import (
    RequirementsExtractionRequest,
    RequirementsExtractionResponse,
)
from app.schemas.specifications import EquipmentCategory
from app.services.embedding_provider import (
    EMBEDDING_MODEL_NAME,
    EmbeddingProviderError,
    OpenAIEmbeddingProvider,
)
from app.services.embedding_text import tender_embedding_text
from app.services.matching import search_equipment
from app.services.quality_report import (
    QualityReportInvalid,
    QualityReportMissing,
    load_latest_quality_report,
)
from app.services.requirement_extraction import extract_requirements

router = APIRouter()


def get_embedding_provider() -> OpenAIEmbeddingProvider:
    if settings.openai_api_key is None or not settings.openai_api_key.get_secret_value().strip():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="embedding provider is not configured")
    return OpenAIEmbeddingProvider(settings.openai_api_key.get_secret_value())


@router.get("/api/quality/latest", response_model=SearchQualityReport)
def latest_quality_report() -> SearchQualityReport:
    try:
        return load_latest_quality_report()
    except QualityReportMissing as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No completed search quality evaluation is available.",
        ) from exc
    except QualityReportInvalid as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The search quality report is unavailable or invalid.",
        ) from exc


@router.get("/health")
def health(session: Session = Depends(get_session)) -> dict[str, str]:
    try:
        session.execute(text("SELECT 1"))
        extension_exists = session.execute(
            text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector')")
        ).scalar_one()
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="database unavailable") from exc
    if not extension_exists:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="pgvector extension unavailable")
    return {"status": "ok", "database": "ok", "pgvector": "ok"}


@router.get("/api/equipment", response_model=EquipmentPage)
def list_equipment(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    category: EquipmentCategory | None = None,
    equipment_type: str | None = Query(default=None, min_length=1, max_length=64),
    session: Session = Depends(get_session),
) -> EquipmentPage:
    filters = []
    if category is not None:
        filters.append(Equipment.category == category.value)
    if equipment_type is not None:
        filters.append(Equipment.equipment_type == equipment_type)
    total = session.scalar(select(func.count()).select_from(Equipment).where(*filters)) or 0
    rows = session.scalars(
        select(Equipment).where(*filters).order_by(Equipment.sku).limit(limit).offset(offset)
    ).all()
    return EquipmentPage(
        items=[EquipmentRead.model_validate(row) for row in rows], total=total, limit=limit, offset=offset
    )


@router.get("/api/equipment/{equipment_id}", response_model=EquipmentRead)
def get_equipment(equipment_id: int, session: Session = Depends(get_session)) -> EquipmentRead:
    equipment = session.get(Equipment, equipment_id)
    if equipment is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="equipment not found")
    return EquipmentRead.model_validate(equipment)


@router.get("/api/catalog/stats", response_model=CatalogStats)
def catalog_stats(session: Session = Depends(get_session)) -> CatalogStats:
    total = session.scalar(select(func.count()).select_from(Equipment)) or 0
    with_embeddings = session.scalar(
        select(func.count()).select_from(Equipment).where(Equipment.embedding.is_not(None))
    ) or 0
    rows = session.execute(
        select(Equipment.category, func.count()).group_by(Equipment.category).order_by(Equipment.category)
    )
    return CatalogStats(total=total, with_embeddings=with_embeddings, by_category=dict(rows.all()))


@router.post("/api/requirements/extract", response_model=RequirementsExtractionResponse)
def extract_tender_requirements(
    request: RequirementsExtractionRequest,
) -> RequirementsExtractionResponse:
    """Extract a reviewable draft without calling an LLM or touching the database."""
    return extract_requirements(request)


@router.post("/api/match", response_model=TenderMatchResponse)
def match_tender(
    request: TenderMatchRequest,
    session: Session = Depends(get_session),
    provider: OpenAIEmbeddingProvider = Depends(get_embedding_provider),
) -> TenderMatchResponse:
    embedded_count = session.scalar(
        select(func.count())
        .select_from(Equipment)
        .where(Equipment.embedding.is_not(None), Equipment.embedding_model == EMBEDDING_MODEL_NAME)
    ) or 0
    if embedded_count == 0:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="catalog embeddings are unavailable; run scripts.embed_catalog first",
        )
    try:
        query_embedding = provider.embed([tender_embedding_text(request)])[0]
    except EmbeddingProviderError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="embedding provider request failed",
        ) from exc
    return search_equipment(session, request, query_embedding)
