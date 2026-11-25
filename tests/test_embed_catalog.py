from contextlib import contextmanager
import sys
from types import SimpleNamespace

import pytest

import scripts.embed_catalog as embed_catalog
from app.services.catalog import generate_catalog
from app.services.embedding_provider import EMBEDDING_DIMENSIONS, EmbeddingProviderError


def _record(sku: str = "PUMP-TEST-01") -> dict:
    return {
        "id": 1,
        "sku": sku,
        "category": "pump",
        "equipment_type": "centrifugal",
        "model_name": "Test pump",
        "vendor": "Test vendor",
        "description": "Тестовый насос для чистой воды",
        "specifications": {
            "flow": {"value": 12.0, "type": "number", "unit": "m3/h"},
        },
    }


class _FakeSessionFactory:
    def __init__(self, row_counts: list[int] | None = None) -> None:
        self.row_counts = list(row_counts or [])
        self.commits = 0
        self.executed = 0

    @contextmanager
    def begin(self):
        try:
            yield self
        except Exception:
            raise
        else:
            self.commits += 1

    def execute(self, _statement):
        self.executed += 1
        rowcount = self.row_counts.pop(0) if self.row_counts else 1
        return SimpleNamespace(rowcount=rowcount)


def test_plan_counts_catalog_items_requests_and_cost_without_tokenizer() -> None:
    rows = generate_catalog(seed=123)
    plan = embed_catalog.estimate_plan(rows, batch_size=32)

    assert plan["items"] == 80
    assert plan["requests"] == 3
    assert plan["characters"] > 0
    assert plan["estimated_tokens_low"] <= plan["estimated_tokens_high"]
    assert plan["estimated_cost_high_usd"] < 0.001


def test_dry_run_needs_no_api_key_or_provider(monkeypatch, capsys) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_catalog", "--dry-run"])
    monkeypatch.setattr(embed_catalog, "load_pending_records", lambda: [_record()])
    monkeypatch.setattr(
        embed_catalog,
        "OpenAIEmbeddingProvider",
        lambda *_args, **_kwargs: pytest.fail("dry-run must not construct a provider"),
    )

    embed_catalog.main()

    output = capsys.readouterr().out
    assert "DRY RUN" in output
    assert "no OpenAI calls" in output
    assert "no database writes" in output
    assert "Pending equipment rows: 1" in output
    assert "Embedding API requests: 1" in output


def test_paid_run_requires_explicit_confirmation_before_database_access(monkeypatch) -> None:
    monkeypatch.setattr(sys, "argv", ["embed_catalog"])
    monkeypatch.setattr(
        embed_catalog,
        "load_pending_records",
        lambda: pytest.fail("missing confirmation must stop before database access"),
    )

    with pytest.raises(SystemExit):
        embed_catalog.main()


def test_persist_batch_commits_each_successful_batch_and_skips_changed_rows(monkeypatch) -> None:
    sessions = _FakeSessionFactory(row_counts=[1, 0])
    monkeypatch.setattr(embed_catalog, "SessionLocal", sessions)
    vector = [0.0] * EMBEDDING_DIMENSIONS

    assert embed_catalog.persist_batch([_record()], [vector]) == (1, 0)
    assert embed_catalog.persist_batch([_record("PUMP-TEST-02")], [vector]) == (0, 1)
    assert sessions.commits == 2
    assert sessions.executed == 2


def test_provider_failure_keeps_prior_batch_commit_for_resume(monkeypatch, capsys) -> None:
    sessions = _FakeSessionFactory()
    monkeypatch.setattr(embed_catalog, "SessionLocal", sessions)

    class FailingProvider:
        calls = 0

        def embed(self, _texts):
            self.calls += 1
            if self.calls == 2:
                raise EmbeddingProviderError("temporary failure")
            return [[0.0] * EMBEDDING_DIMENSIONS]

    records = [_record("PUMP-TEST-01"), _record("PUMP-TEST-02")]
    with pytest.raises(SystemExit, match="1 rows from prior batches are committed"):
        embed_catalog.index_records(records, FailingProvider(), batch_size=1)

    assert sessions.commits == 1
    assert "Committed batch 1/2: 1 saved" in capsys.readouterr().out
