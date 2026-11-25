from collections.abc import Iterable, Sequence


def recall_at_k(ranked_ids: Sequence[str], relevant_ids: Iterable[str], k: int) -> float:
    """Compute recall for a ranked result list and a labeled relevant set."""
    if k < 1:
        raise ValueError("k must be at least 1")
    relevant = set(relevant_ids)
    if not relevant:
        raise ValueError("relevant_ids must not be empty")
    return len(set(ranked_ids[:k]) & relevant) / len(relevant)


def recall_at_1_3_5(ranked_ids: Sequence[str], relevant_ids: Iterable[str]) -> dict[str, float]:
    """Return Recall@1/3/5; callers supply independently labeled relevant IDs."""
    relevant = set(relevant_ids)
    if not relevant:
        raise ValueError("relevant_ids must not be empty")
    return {f"recall@{k}": recall_at_k(ranked_ids, relevant, k) for k in (1, 3, 5)}


def reciprocal_rank(ranked_ids: Sequence[str], relevant_ids: Iterable[str]) -> float:
    relevant = set(relevant_ids)
    if not relevant:
        raise ValueError("relevant_ids must not be empty")
    for rank, item_id in enumerate(ranked_ids, start=1):
        if item_id in relevant:
            return 1.0 / rank
    return 0.0


def exact_top_k_overlap(approximate_ids: Sequence[str], exact_ids: Sequence[str], k: int = 5) -> float:
    if k < 1:
        raise ValueError("k must be at least 1")
    approximate = set(approximate_ids[:k])
    expected = set(exact_ids[:k])
    if not expected:
        return 1.0 if not approximate else 0.0
    return len(approximate & expected) / len(expected)


def empty_result_correct(ranked_ids: Sequence[str], relevant_ids: Iterable[str]) -> bool | None:
    """Score only explicitly empty relevance sets; positive cases are not applicable."""
    if set(relevant_ids):
        return None
    return len(ranked_ids) == 0


def empty_result_accuracy(observations: Iterable[bool | None]) -> float | None:
    """Average empty-set correctness, returning None when no negative cases exist."""
    evaluated = [value for value in observations if value is not None]
    if not evaluated:
        return None
    return sum(evaluated) / len(evaluated)


def technical_top_k_fill(returned_count: int, eligible_count: int, k: int = 5) -> float:
    """Measure whether search filled top-k from all technically eligible catalog rows."""
    if k < 1 or returned_count < 0 or eligible_count < 0:
        raise ValueError("counts must be non-negative and k must be at least 1")
    expected_count = min(k, eligible_count)
    if expected_count == 0:
        return 1.0
    return min(returned_count, expected_count) / expected_count


def embedding_coverage(eligible_count: int, embedded_eligible_count: int) -> float:
    if eligible_count < 0 or embedded_eligible_count < 0 or embedded_eligible_count > eligible_count:
        raise ValueError("embedding counts must be within the eligible catalog count")
    if eligible_count == 0:
        return 1.0
    return embedded_eligible_count / eligible_count
