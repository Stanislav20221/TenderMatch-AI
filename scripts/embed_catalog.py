import argparse
import math
from collections.abc import Sequence
from typing import Any

from sqlalchemy import or_, select, text, update

from app.config import settings
from app.db.session import SessionLocal
from app.models import Equipment
from app.services.embedding_provider import (
    EMBEDDING_MODEL_NAME,
    EMBEDDING_DIMENSIONS,
    EmbeddingProvider,
    EmbeddingProviderError,
    MAX_EMBEDDING_INPUT_BYTES,
    OpenAIEmbeddingProvider,
)
from app.services.embedding_text import equipment_embedding_text

DEFAULT_BATCH_SIZE = 32
# 32 x the API's per-input ceiling (8192 tokens) remains below its 300,000-token request cap.
MAX_BATCH_SIZE = 32
# Standard direct Embeddings API rate reported by OpenAI model docs on 2026-11-25.
INPUT_PRICE_PER_MILLION_USD = 0.02
EmbeddingRecord = dict[str, Any]


def pending_statement():
    return (
        select(
            Equipment.id,
            Equipment.sku,
            Equipment.category,
            Equipment.equipment_type,
            Equipment.model_name,
            Equipment.vendor,
            Equipment.description,
            Equipment.specifications,
        )
        .where(
            or_(
                Equipment.embedding.is_(None),
                Equipment.embedding_model.is_distinct_from(EMBEDDING_MODEL_NAME),
            )
        )
        .order_by(Equipment.sku)
    )


def load_pending_records() -> list[EmbeddingRecord]:
    """Read a consistent candidate snapshot in a transaction the database forbids writing to."""
    with SessionLocal() as session:
        session.execute(text("SET TRANSACTION READ ONLY"))
        return [dict(row) for row in session.execute(pending_statement()).mappings().all()]


def make_embedding_texts(records: Sequence[EmbeddingRecord]) -> list[str]:
    texts = [equipment_embedding_text(record) for record in records]
    for record, input_text in zip(records, texts, strict=True):
        # UTF-8 byte count is a conservative upper bound on token count and avoids a tokenizer dependency.
        if len(input_text.encode("utf-8")) > MAX_EMBEDDING_INPUT_BYTES:
            raise ValueError(
                f"SKU {record['sku']} exceeds the conservative "
                f"{MAX_EMBEDDING_INPUT_BYTES}-byte per-input safety limit"
            )
    return texts


def estimate_plan(records: Sequence[EmbeddingRecord], batch_size: int) -> dict[str, int | float]:
    if not 1 <= batch_size <= MAX_BATCH_SIZE:
        raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}")
    texts = make_embedding_texts(records)
    character_count = sum(len(input_text) for input_text in texts)
    return {
        "items": len(records),
        "requests": math.ceil(len(records) / batch_size) if records else 0,
        "characters": character_count,
        "estimated_tokens_low": math.ceil(character_count / 4),
        "estimated_tokens_high": math.ceil(character_count / 2),
        "estimated_cost_low_usd": math.ceil(character_count / 4) * INPUT_PRICE_PER_MILLION_USD / 1_000_000,
        "estimated_cost_high_usd": math.ceil(character_count / 2) * INPUT_PRICE_PER_MILLION_USD / 1_000_000,
        "largest_utf8_input_bytes": max((len(input_text.encode("utf-8")) for input_text in texts), default=0),
    }


def persist_batch(records: Sequence[EmbeddingRecord], vectors: Sequence[Sequence[float]]) -> tuple[int, int]:
    if len(records) != len(vectors):
        raise ValueError("The provider must return one embedding per equipment row")

    saved = 0
    with SessionLocal.begin() as session:
        for record, vector in zip(records, vectors, strict=True):
            unchanged = (
                (Equipment.sku == record["sku"])
                & (Equipment.category == record["category"])
                & (Equipment.equipment_type == record["equipment_type"])
                & (Equipment.model_name == record["model_name"])
                & (Equipment.vendor == record["vendor"])
                & (Equipment.description == record["description"])
                & (Equipment.specifications == record["specifications"])
            )
            still_pending = or_(
                Equipment.embedding.is_(None),
                Equipment.embedding_model.is_distinct_from(EMBEDDING_MODEL_NAME),
            )
            result = session.execute(
                update(Equipment)
                .where(Equipment.id == record["id"], unchanged, still_pending)
                .values(embedding=list(vector), embedding_model=EMBEDDING_MODEL_NAME)
            )
            saved += result.rowcount or 0
    return saved, len(records) - saved


def print_plan(plan: dict[str, int | float], batch_size: int) -> None:
    print("DRY RUN - no OpenAI calls and no database writes")
    print(f"Model: {EMBEDDING_MODEL_NAME} ({EMBEDDING_DIMENSIONS} dimensions)")
    print(f"Pending equipment rows: {plan['items']}")
    print(f"Embedding API requests: {plan['requests']} (batch size {batch_size})")
    print(f"Text characters: {plan['characters']}; largest UTF-8 input: {plan['largest_utf8_input_bytes']} bytes")
    print(
        "Approximate input tokens: "
        f"{plan['estimated_tokens_low']}-{plan['estimated_tokens_high']} "
        "(heuristic 2-4 characters/token; not tokenizer-exact)"
    )
    print(
        "Approximate standard cost at $0.02 / 1M input tokens: "
        f"${plan['estimated_cost_low_usd']:.8f}-${plan['estimated_cost_high_usd']:.8f} USD"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Create real OpenAI embeddings for catalog rows")
    parser.add_argument(
        "--batch-size",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        choices=range(1, MAX_BATCH_SIZE + 1),
        help=f"rows per API request (1–{MAX_BATCH_SIZE}; default {DEFAULT_BATCH_SIZE})",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="read pending rows in a read-only DB transaction and estimate usage without OpenAI",
    )
    parser.add_argument(
        "--confirm-paid-api-calls",
        action="store_true",
        help="required confirmation before any paid OpenAI embeddings request",
    )
    args = parser.parse_args()
    if not args.dry_run and not args.confirm_paid_api_calls:
        parser.error("Real indexing may incur charges; pass --confirm-paid-api-calls to proceed")
    return args


def index_records(
    records: Sequence[EmbeddingRecord], provider: EmbeddingProvider, batch_size: int
) -> tuple[int, int]:
    batch_count = math.ceil(len(records) / batch_size) if records else 0
    saved_total = 0
    skipped_total = 0
    for batch_number, start in enumerate(range(0, len(records), batch_size), start=1):
        batch = records[start : start + batch_size]
        try:
            vectors = provider.embed(make_embedding_texts(batch))
        except EmbeddingProviderError as exc:
            raise SystemExit(
                f"Embedding batch {batch_number}/{batch_count} failed; "
                f"{saved_total} rows from prior batches are committed. {exc}"
            ) from None
        saved, skipped = persist_batch(batch, vectors)
        saved_total += saved
        skipped_total += skipped
        print(
            f"Committed batch {batch_number}/{batch_count}: "
            f"{saved} saved, {skipped} skipped because indexed data changed"
        )
    return saved_total, skipped_total


def main() -> None:
    args = parse_args()
    records = load_pending_records()
    plan = estimate_plan(records, args.batch_size)
    if args.dry_run:
        print_plan(plan, args.batch_size)
        return

    if settings.openai_api_key is None or not settings.openai_api_key.get_secret_value().strip():
        raise SystemExit("OPENAI_API_KEY is required after paid-call confirmation")
    if not records:
        print(f"No catalog rows need embeddings for {EMBEDDING_MODEL_NAME}")
        return

    provider = OpenAIEmbeddingProvider(settings.openai_api_key.get_secret_value())
    saved_total, skipped_total = index_records(records, provider, args.batch_size)

    print(f"Created or refreshed embeddings for {saved_total} catalog rows")
    if skipped_total:
        raise SystemExit(
            f"{skipped_total} rows changed while indexing; rerun after reviewing the catalog changes"
        )


if __name__ == "__main__":
    main()
