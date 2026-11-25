import os
import math
from pathlib import Path
from urllib.parse import urlparse

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from app.models import Equipment
from app.schemas.matching import TenderMatchRequest
from app.services.embedding_provider import EMBEDDING_MODEL_NAME
from app.services.catalog import generate_catalog, load_catalog_records
from app.services.compatibility import classify_compatibility
from app.services.exact_search import exact_search_without_vector_index
from app.services.matching import search_equipment

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL is not configured")


def _require_isolated_database(url: str) -> None:
    parsed = urlparse(url)
    database_name = parsed.path.lstrip("/")
    if (
        database_name != "tendermatch_test"
        or parsed.hostname not in {"localhost", "127.0.0.1"}
        or parsed.port != 55434
    ):
        raise RuntimeError(
            "Integration tests only run against the Compose-isolated local "
            "tendermatch_test database on 127.0.0.1:55434"
        )


def test_migrations_catalog_count_and_idempotent_sku_load() -> None:
    assert TEST_DATABASE_URL is not None
    _require_isolated_database(TEST_DATABASE_URL)
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    try:
        with engine.begin() as connection:
            config = Config(str(PROJECT_ROOT / "alembic.ini"))
            config.attributes["connection"] = connection
            command.downgrade(config, "base")
            command.upgrade(config, "head")

        with Session(engine) as session, session.begin():
            assert session.execute(
                text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname='vector')")
            ).scalar_one()
            index_exists = session.execute(
                text("SELECT EXISTS (SELECT 1 FROM pg_indexes WHERE indexname='ix_equipment_embedding_hnsw')")
            ).scalar_one()
            assert index_exists
            records = generate_catalog()
            assert load_catalog_records(session, records) == 80
            assert session.execute(text("SELECT count(*) FROM equipment")).scalar_one() == 80
            assert load_catalog_records(session, records) == 80
            assert session.execute(text("SELECT count(*) FROM equipment")).scalar_one() == 80
            assert session.execute(text("SELECT count(*) = count(DISTINCT sku) FROM equipment")).scalar_one()
            assert session.execute(text("SELECT count(*) FROM equipment WHERE embedding IS NOT NULL")).scalar_one() == 0

            first_pump = session.scalar(select(Equipment).where(Equipment.sku == "TM-PMP-001"))
            assert first_pump is not None
            first_pump.embedding = [1.0] + [0.0] * 1535
            first_pump.embedding_model = EMBEDDING_MODEL_NAME
            session.flush()
            assert load_catalog_records(session, records) == 80
            session.refresh(first_pump)
            assert first_pump.embedding is not None, "unchanged indexed text should preserve its embedding"

            changed_records = [dict(record) for record in records]
            changed_records[0] = {**changed_records[0], "description": records[0]["description"] + " updated"}
            assert load_catalog_records(session, changed_records) == 80
            session.refresh(first_pump)
            assert first_pump.embedding is None, "changed indexed text must invalidate its embedding"
            assert first_pump.embedding_model is None

            pumps = session.scalars(
                select(Equipment).where(Equipment.category == "pump").order_by(Equipment.sku)
            ).all()
            for index, pump in enumerate(pumps):
                angle = index * math.pi / 32
                pump.embedding = [math.cos(angle), math.sin(angle)] + [0.0] * 1534
                pump.embedding_model = EMBEDDING_MODEL_NAME
            session.flush()
            query_vector = [1.0, 0.0] + [0.0] * 1534

            top_five_request = TenderMatchRequest(query="pump", category="pump", top_k=5, exact=True)
            savepoint = session.begin_nested()
            exact_top_five = search_equipment(session, top_five_request, query_vector)
            savepoint.rollback()
            assert [item.equipment.sku for item in exact_top_five.items] == [
                "TM-PMP-001", "TM-PMP-002", "TM-PMP-003", "TM-PMP-004", "TM-PMP-005"
            ]
            similarities = [item.similarity for item in exact_top_five.items]
            assert similarities == sorted(similarities, reverse=True)
            assert exact_top_five.count == exact_top_five.top_k == 5
            assert exact_top_five.eligible_count == 16

            hnsw_request = top_five_request.model_copy(update={"exact": False})
            hnsw_results = search_equipment(session, hnsw_request, query_vector)
            assert [item.equipment.sku for item in hnsw_results.items] == [
                item.equipment.sku for item in exact_top_five.items
            ]
            assert hnsw_results.items[0].similarity > hnsw_results.items[-1].similarity

            session.execute(text("SET LOCAL enable_seqscan = off"))
            plan = session.execute(
                text(
                    "EXPLAIN (COSTS OFF) SELECT sku FROM equipment "
                    "WHERE embedding IS NOT NULL "
                    "ORDER BY embedding <=> CAST(:query_vector AS vector) LIMIT 5"
                ),
                {"query_vector": "[1,0," + ",".join(["0"] * 1534) + "]"},
            ).scalars().all()
            assert any("ix_equipment_embedding_hnsw" in line for line in plan), "HNSW index was not selected"

            savepoint = session.begin_nested()
            with exact_search_without_vector_index(session):
                exact_plan = session.execute(
                    text(
                        "EXPLAIN (COSTS OFF) WITH match_candidates AS MATERIALIZED ("
                        "SELECT * FROM equipment WHERE embedding IS NOT NULL) "
                        "SELECT sku FROM match_candidates "
                        "ORDER BY embedding <=> CAST(:query_vector AS vector) LIMIT 5"
                    ),
                    {"query_vector": "[1,0," + ",".join(["0"] * 1534) + "]"},
                ).scalars().all()
            savepoint.rollback()
            assert any("Seq Scan on equipment" in line for line in exact_plan)
            assert any("CTE Scan on match_candidates" in line for line in exact_plan)
            assert not any("ix_equipment_embedding_hnsw" in line for line in exact_plan)

            strict_request = TenderMatchRequest.model_validate(
                {
                    "query": "high-flow pump, 400 V",
                    "category": "pump",
                    "requirements": {
                        "flow": {"type": "number", "unit": "m3/h", "operator": "gte", "value": 20},
                        "head": {"type": "number", "unit": "m", "operator": "gte", "value": 25},
                        "voltage": {"type": "number", "unit": "V", "operator": "eq", "value": 400},
                    },
                }
            )
            filtered_hnsw = search_equipment(session, strict_request, query_vector)
            savepoint = session.begin_nested()
            filtered_exact = search_equipment(
                session, strict_request.model_copy(update={"exact": True}), query_vector
            )
            savepoint.rollback()
            assert [item.equipment.sku for item in filtered_hnsw.items] == [
                "TM-PMP-011", "TM-PMP-016"
            ]
            assert [item.equipment.sku for item in filtered_exact.items] == [
                item.equipment.sku for item in filtered_hnsw.items
            ]
            assert filtered_hnsw.count == filtered_hnsw.eligible_count == 2

            missing_voltage = session.scalar(select(Equipment).where(Equipment.sku == "TM-PMP-011"))
            assert missing_voltage is not None
            missing_voltage.specifications = {
                key: value for key, value in missing_voltage.specifications.items() if key != "voltage"
            }
            session.flush()
            constrained_request = TenderMatchRequest.model_validate(
                {
                    "query": "high-flow pump, 400 V",
                    "category": "pump",
                    "requirements": {
                        "flow": {"type": "number", "unit": "m3/h", "operator": "gte", "value": 20},
                        "head": {"type": "number", "unit": "m", "operator": "gte", "value": 25},
                        "voltage": {"type": "number", "unit": "V", "operator": "eq", "value": 400},
                    },
                    "exact": True,
                }
            )
            constrained = search_equipment(session, constrained_request, query_vector)
            assert [item.equipment.sku for item in constrained.items] == ["TM-PMP-016"]
            assert [item.equipment.sku for item in constrained.unknown_items] == ["TM-PMP-011"]
            assert constrained.unknown_items[0].compatible is None
            assert constrained.items[0].pump_working_point_verified is False
            assert "Q-H" in constrained.items[0].technical_note
    finally:
        with engine.begin() as connection:
            if connection.execute(text("SELECT to_regclass('public.equipment') IS NOT NULL")).scalar_one():
                connection.execute(text("DELETE FROM equipment"))
        engine.dispose()


def test_missing_required_specification_is_unknown_and_mismatch_is_incompatible() -> None:
    assert TEST_DATABASE_URL is not None
    _require_isolated_database(TEST_DATABASE_URL)
    engine = create_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    try:
        with engine.begin() as connection:
            config = Config(str(PROJECT_ROOT / "alembic.ini"))
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

        vector = [1.0] + [0.0] * 1535
        common = {
            "pressure_class": {"value": 16.0, "type": "number", "unit": "bar"},
            "nominal_diameter": {"value": 100, "type": "integer", "unit": "mm"},
        }
        confirmed_specs = dict(common)
        unknown_specs = {"pressure_class": common["pressure_class"]}
        incompatible_specs = {
            **common,
            "pressure_class": {"value": 6.0, "type": "number", "unit": "bar"},
        }
        rows = [
            Equipment(
                sku=sku,
                category="valve",
                equipment_type="unknown-test",
                model_name=sku,
                vendor="Integration test",
                description="Temporary compatibility-state test item",
                specifications=specifications,
                embedding=vector,
                embedding_model=EMBEDDING_MODEL_NAME,
            )
            for sku, specifications in (
                ("TM-TEST-STATE-CONFIRMED", confirmed_specs),
                ("TM-TEST-STATE-UNKNOWN", unknown_specs),
                ("TM-TEST-STATE-INCOMPATIBLE", incompatible_specs),
            )
        ]
        with Session(engine) as session:
            try:
                session.add_all(rows)
                session.flush()
                request = TenderMatchRequest.model_validate(
                    {
                        "query": "valve DN100, pressure class at least 10 bar",
                        "category": "valve",
                        "equipment_type": "unknown-test",
                        "requirements": {
                            "nominal_diameter": {
                                "type": "integer", "unit": "mm", "operator": "eq", "value": 100,
                            },
                            "pressure_class": {
                                "type": "number", "unit": "bar", "operator": "gte", "value": 10,
                            },
                        },
                        "exact": True,
                    }
                )

                result = search_equipment(session, request, vector)

                assert [item.equipment.sku for item in result.items] == ["TM-TEST-STATE-CONFIRMED"]
                assert result.items[0].compatibility_status == "confirmed"
                assert result.items[0].compatible is True
                assert [item.equipment.sku for item in result.unknown_items] == ["TM-TEST-STATE-UNKNOWN"]
                assert result.unknown_items[0].compatibility_status == "unknown"
                assert result.unknown_items[0].compatible is None
                assert result.unknown_items[0].unknown_requirements == ["nominal_diameter"]
                assert classify_compatibility(incompatible_specs, request.requirements).status == "incompatible"
                returned_skus = {
                    item.equipment.sku for item in [*result.items, *result.unknown_items]
                }
                assert "TM-TEST-STATE-INCOMPATIBLE" not in returned_skus
            finally:
                # Keep even the isolated test database clean; all three temporary rows are rolled back.
                session.rollback()
    finally:
        engine.dispose()
