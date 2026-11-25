from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import and_, case, func, not_, or_, select, text
from sqlalchemy.orm import Session, aliased

from app.models import Equipment
from app.schemas.equipment import EquipmentRead
from app.schemas.matching import (
    MatchItem,
    SpecificationRequirement,
    TenderMatchRequest,
    TenderMatchResponse,
)
from app.services.compatibility import classify_compatibility
from app.services.embedding_provider import EMBEDDING_MODEL_NAME
from app.services.exact_search import exact_search_without_vector_index


def _requirement_expressions(name: str, requirement: SpecificationRequirement):
    raw = Equipment.specifications[name]
    raw_value = raw["value"]
    json_type = func.jsonb_typeof(raw_value)
    expected_json_type = {
        "number": "number",
        "integer": "number",
        "text": "string",
        "boolean": "boolean",
    }[requirement.type]
    value_shape_valid = json_type == expected_json_type
    if requirement.type == "integer":
        value_shape_valid = and_(
            value_shape_valid,
            raw_value.as_string().op("~")(r"^-?[0-9]+$"),
        )
    unit_match = (
        raw["unit"].as_string().is_(None)
        if requirement.unit is None
        else raw["unit"].as_string() == requirement.unit
    )
    metadata_is_valid = func.coalesce(
        and_(
            raw["type"].as_string() == requirement.type,
            unit_match,
            value_shape_valid,
        ),
        False,
    )

    if requirement.type == "number":
        value = case((json_type == "number", raw_value.as_float()), else_=None)
    elif requirement.type == "integer":
        value = case((json_type == "number", raw_value.as_integer()), else_=None)
    elif requirement.type == "text":
        value = case((json_type == "string", raw_value.as_string()), else_=None)
    else:
        value = case((json_type == "boolean", raw_value.as_boolean()), else_=None)

    if requirement.operator == "eq":
        comparison = value == requirement.value
    elif requirement.operator == "gte":
        comparison = value >= requirement.value
    elif requirement.operator == "lte":
        comparison = value <= requirement.value
    else:
        comparison = and_(value >= requirement.value, value <= requirement.upper_value)

    satisfied = func.coalesce(and_(metadata_is_valid, comparison), False)
    unknown = not_(metadata_is_valid)
    return satisfied, unknown


def _requirement_filters(requirements: dict[str, SpecificationRequirement], status: str):
    if not requirements:
        return [] if status == "confirmed" else [text("false")]

    expressions = [_requirement_expressions(name, value) for name, value in requirements.items()]
    satisfied = [entry[0] for entry in expressions]
    unknown = [entry[1] for entry in expressions]
    if status == "confirmed":
        return [and_(*satisfied)]
    if status == "unknown":
        # Unknown candidates must have no known failing requirement and at least one
        # missing or untrustworthy required value.
        may_match = [or_(is_satisfied, is_unknown) for is_satisfied, is_unknown in expressions]
        return [and_(or_(*unknown), *may_match)]
    raise ValueError(f"Unsupported compatibility status: {status}")


def _base_filters(request: TenderMatchRequest):
    filters = []
    if request.category is not None:
        filters.append(Equipment.category == request.category.value)
    if request.equipment_type is not None:
        filters.append(Equipment.equipment_type == request.equipment_type)
    return filters


def build_search_statement(
    request: TenderMatchRequest,
    query_embedding: list[float],
    status: str = "confirmed",
):
    """Build the filtered cosine query; hard compatibility predicates precede ranking."""
    filters = [
        Equipment.embedding.is_not(None),
        Equipment.embedding_model == EMBEDDING_MODEL_NAME,
        *_base_filters(request),
        *_requirement_filters(request.requirements, status),
    ]
    if request.exact:
        # Prevent PostgreSQL from using the base-table HNSW ordering path.
        candidates = (
            select(Equipment)
            .where(*filters)
            .cte("match_candidates")
            .prefix_with("MATERIALIZED", dialect="postgresql")
        )
        candidate_equipment = aliased(Equipment, candidates)
        distance = candidate_equipment.embedding.cosine_distance(query_embedding)
        return (
            select(candidate_equipment, distance.label("distance"))
            .order_by(distance, candidate_equipment.sku)
            .limit(request.top_k)
        )

    distance = Equipment.embedding.cosine_distance(query_embedding)
    return (
        select(Equipment, distance.label("distance"))
        .where(*filters)
        .order_by(distance, Equipment.sku)
        .limit(request.top_k)
    )


@contextmanager
def _filtered_hnsw_scan(session: Session) -> Iterator[None]:
    """Ask pgvector to continue HNSW scanning until filtered top-k is filled."""
    session.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    yield


def _to_item(equipment, distance_value: float, request: TenderMatchRequest, status: str) -> MatchItem | None:
    evaluation = classify_compatibility(equipment.specifications, request.requirements)
    if request.requirements:
        if evaluation.status != status:
            return None
        result_status = status
    else:
        # With no technical constraints the search may still rank by text, but
        # it must not claim that requirements were verified.
        if status != "confirmed" or evaluation.status != "not_specified":
            return None
        result_status = "not_specified"
    is_pump = equipment.category == "pump"
    note = None
    if is_pump:
        if {"flow", "head"}.issubset(request.requirements):
            note = "Q и H проверены как отдельные ограничения. Рабочая точка не подтверждена: Q-H кривая отсутствует."
        else:
            note = "Рабочая точка насоса не подтверждена: Q-H кривая в каталоге отсутствует."
    return MatchItem(
        equipment=EquipmentRead.model_validate(equipment),
        similarity=round(1.0 - float(distance_value), 6),
        compatibility_status=result_status,
        compatible=True if result_status == "confirmed" else None,
        matched_requirements=list(evaluation.matched_requirements),
        unknown_requirements=list(evaluation.unknown_requirements),
        pump_working_point_verified=False if is_pump else None,
        technical_note=note,
    )


def search_equipment(
    session: Session,
    request: TenderMatchRequest,
    query_embedding: list[float],
) -> TenderMatchResponse:
    base_filters = _base_filters(request)
    confirmed_filters = _requirement_filters(request.requirements, "confirmed")
    unknown_filters = _requirement_filters(request.requirements, "unknown")

    eligible_count = session.scalar(
        select(func.count()).select_from(Equipment).where(*base_filters, *confirmed_filters)
    ) or 0
    unknown_count = session.scalar(
        select(func.count()).select_from(Equipment).where(*base_filters, *unknown_filters)
    ) or 0
    embedded_eligible_count = session.scalar(
        select(func.count())
        .select_from(Equipment)
        .where(
            *base_filters,
            *confirmed_filters,
            Equipment.embedding.is_not(None),
            Equipment.embedding_model == EMBEDDING_MODEL_NAME,
        )
    ) or 0

    confirmed_statement = build_search_statement(request, query_embedding, "confirmed")
    unknown_statement = build_search_statement(request, query_embedding, "unknown")
    vector_context = (
        exact_search_without_vector_index(session)
        if request.exact
        else _filtered_hnsw_scan(session)
    )
    with vector_context:
        confirmed_rows = session.execute(confirmed_statement).all()
        unknown_rows = session.execute(unknown_statement).all() if request.requirements else []

    items = [
        item
        for equipment, distance_value in confirmed_rows
        if (item := _to_item(equipment, distance_value, request, "confirmed")) is not None
    ]
    unknown_items = [
        item
        for equipment, distance_value in unknown_rows
        if (item := _to_item(equipment, distance_value, request, "unknown")) is not None
    ]
    return TenderMatchResponse(
        query=request.query,
        embedding_model=EMBEDDING_MODEL_NAME,
        top_k=request.top_k,
        count=len(items),
        eligible_count=eligible_count,
        embedded_eligible_count=embedded_eligible_count,
        unknown_candidate_count=unknown_count,
        items=items,
        unknown_items=unknown_items,
    )
