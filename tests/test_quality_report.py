import json
from pathlib import Path

from fastapi.testclient import TestClient

import app.services.quality_report as quality_report_service
from app.main import app

client = TestClient(app)


def test_latest_quality_endpoint_returns_valid_evaluation_data() -> None:
    response = client.get("/api/quality/latest")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "evaluated"
    assert payload["query_count"] == 20
    assert len(payload["per_query"]) == 20
    assert payload["mean_metrics"]["exact_recall@1"] is not None
    assert payload["mean_metrics"]["hnsw_exact_overlap@5"] is not None


def test_latest_quality_endpoint_returns_404_when_report_is_missing(monkeypatch) -> None:
    monkeypatch.setattr(
        quality_report_service,
        "REPORT_PATH",
        Path(__file__).with_name("quality-report-does-not-exist.json"),
    )

    response = client.get("/api/quality/latest")

    assert response.status_code == 404
    assert response.json() == {"detail": "No completed search quality evaluation is available."}


def test_latest_quality_endpoint_returns_503_for_corrupt_or_unfinished_report(monkeypatch) -> None:
    monkeypatch.setattr(quality_report_service, "REPORT_PATH", Path(__file__))

    monkeypatch.setattr(quality_report_service, "read_report_text", lambda _path: "{")
    corrupt = client.get("/api/quality/latest")
    assert corrupt.status_code == 503

    monkeypatch.setattr(
        quality_report_service,
        "read_report_text",
        lambda _path: json.dumps({"status": "reference_audit_only_not_evaluated"}),
    )
    unfinished = client.get("/api/quality/latest")
    assert unfinished.status_code == 503
    assert "reports" not in unfinished.json()["detail"]

    def invalid_encoding(_path):
        raise UnicodeDecodeError("utf-8", b"\xff", 0, 1, "invalid")

    monkeypatch.setattr(quality_report_service, "read_report_text", invalid_encoding)
    invalid_encoding = client.get("/api/quality/latest")
    assert invalid_encoding.status_code == 503


def test_endpoint_does_not_accept_a_client_selected_report_path() -> None:
    response = client.get("/api/quality/latest?path=C%3A%2Foutside%2Freport.json")

    assert response.status_code == 200
    assert response.json()["status"] == "evaluated"
