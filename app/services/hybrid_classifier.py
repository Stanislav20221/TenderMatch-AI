from app.schemas.classification import (
    ClassificationConflict,
    ClassificationLabel,
    ClassificationMethodResult,
)
from app.schemas.specifications import equipment_type_is_valid


def combine_classifications(
    rules: ClassificationLabel,
    llm: ClassificationLabel,
) -> tuple[ClassificationLabel, list[ClassificationConflict], str]:
    """Combine independent labels without treating an unknown as a veto.

    A value reported by just one method is retained for user review. Conflicting
    non-null values are never resolved by preferring either method.
    """
    conflicts: list[ClassificationConflict] = []
    category_conflict = (
        rules.category is not None
        and llm.category is not None
        and rules.category != llm.category
    )
    type_conflict = (
        rules.equipment_type is not None
        and llm.equipment_type is not None
        and rules.equipment_type != llm.equipment_type
    )

    if category_conflict:
        conflicts.append(
            ClassificationConflict(
                field="category", rules_value=rules.category.value, llm_value=llm.category.value
            )
        )
    if type_conflict:
        conflicts.append(
            ClassificationConflict(
                field="equipment_type", rules_value=rules.equipment_type, llm_value=llm.equipment_type
            )
        )

    # A genuine category conflict prevents both labels from being safely paired.
    # Unknown from one method, however, is not a disagreement with the other.
    category = None if category_conflict else rules.category or llm.category
    if category_conflict:
        equipment_type = None
    elif type_conflict:
        equipment_type = None
    elif rules.equipment_type is not None and llm.equipment_type is not None:
        equipment_type = rules.equipment_type
    else:
        equipment_type = rules.equipment_type or llm.equipment_type

    # Keep category/type pairs valid even if a future method adds new labels.
    if category is None or not equipment_type_is_valid(category, equipment_type):
        equipment_type = None

    both_out_of_scope = rules.out_of_scope and llm.out_of_scope
    category_agrees = rules.category == llm.category and rules.category is not None
    type_agrees = rules.equipment_type == llm.equipment_type
    scope_agrees = rules.out_of_scope == llm.out_of_scope
    both_classified = rules.category is not None and llm.category is not None
    source_agrees = (
        category_agrees
        and type_agrees
        and scope_agrees
        and not conflicts
    )
    sole_category_source = (
        (rules.category is None and llm.category is not None)
        or (llm.category is None and rules.category is not None)
    )
    if category_conflict or type_conflict:
        source = "unresolved"
    elif source_agrees:
        source = "agreement"
    elif sole_category_source:
        source = "llm" if rules.category is None else "rules"
    elif category is None:
        source = "unresolved"
    else:
        # Same category but a type supplied by only one method.
        source = "llm" if rules.equipment_type is None and llm.equipment_type else "rules"

    ambiguous = (
        rules.ambiguous
        or llm.ambiguous
        or category_conflict
        or type_conflict
        or category is None
        or equipment_type is None
        or not both_classified
        or not scope_agrees
    )
    needs_review = (
        rules.needs_review
        or llm.needs_review
        or ambiguous
        or category is None
        or equipment_type is None
    )

    return (
        ClassificationLabel(
            category=category,
            equipment_type=equipment_type,
            ambiguous=ambiguous,
            needs_review=needs_review,
            out_of_scope=both_out_of_scope and category is None,
        ),
        conflicts,
        source,
    )


def method_result(result: ClassificationLabel, source: str) -> ClassificationMethodResult:
    return ClassificationMethodResult(source=source, **result.model_dump())
