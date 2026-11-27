import json
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.api import routes
from app.db.session import get_session
from app.main import app


ROOT = Path(__file__).resolve().parents[1]
REGRESSION_CASES = json.loads((ROOT / "data" / "functional_search_regression.json").read_text(encoding="utf-8"))
CATALOG = json.loads((ROOT / "data" / "catalog.json").read_text(encoding="utf-8"))


def test_search_api_returns_separate_semantic_functional_and_technical_results():
    case = next(value for value in REGRESSION_CASES if value["query_id"] == "FSEARCH-B")
    rows = []
    for index, record in enumerate(CATALOG):
        rows.append((SimpleNamespace(
            id=index + 1,
            sku=record["sku"],
            category=record["category"],
            equipment_type=record["equipment_type"],
            model_name=record["model_name"],
            vendor=record["vendor"],
            description=record["description"],
            specifications=record["specifications"],
            embedding_model="text-embedding-3-small",
            created_at=datetime.now(UTC),
        ), 0.01 if record["sku"] == "TM-FLM-001" else 0.2 if record["sku"] == "TM-SNS-013" else 0.5 + index / 10000))
    rows.sort(key=lambda item: (item[1], item[0].sku))

    class TestEmbeddingProvider:
        def embed(self, texts):
            assert len(texts) == 1
            return [[0.0] * 1536]

    class Result:
        def all(self):
            return rows

    class ReadOnlySessionStub:
        def __init__(self):
            self.counts = iter((80, 80, 0, 80, 0))

        def scalar(self, _statement):
            return next(self.counts)

        def execute(self, _statement):
            return Result()

    previous_overrides = app.dependency_overrides.copy()

    def session_override():
        yield ReadOnlySessionStub()

    app.dependency_overrides[get_session] = session_override
    app.dependency_overrides[routes.get_embedding_provider] = TestEmbeddingProvider
    try:
        response = TestClient(app).post("/api/match", json={
            "query": case["query"],
            "category": None,
            "requirements": {},
            "top_k": 5,
            "exact": False,
        })
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(previous_overrides)

    assert response.status_code == 200
    payload = response.json()
    assert payload["functional_intent"]["category"] == "sensor"
    assert payload["functional_intent"]["applied_as_category_filter"] is False
    assert [item["equipment"]["sku"] for item in payload["items"]] == ["TM-SNS-013"]
    assert payload["items"][0]["similarity"] == 0.8
    assert payload["items"][0]["compatibility_status"] == "not_specified"
    assert payload["items"][0]["functional_status"] == "confirmed"
    assert payload["excluded_count"] == 79
    assert payload["excluded_items"][0]["equipment"]["sku"] == "TM-FLM-001"
