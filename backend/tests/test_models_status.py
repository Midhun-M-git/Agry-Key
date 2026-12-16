"""Regression tests for accurate aggregate counts on /api/v1/models/status."""

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.forecasting import ForecastModelVersion

client = TestClient(app)


def test_models_status_counts_all_matching_rows_and_prioritizes_promoted():
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    district = "TestModelsStatusDist"
    created = []

    for i in range(3):
        created.append(
            ForecastModelVersion(
                model_name="log_ets",
                model_version=f"promoted-{i}",
                commodity_name="Banana",
                district=district,
                market_name="ALL",
                price_unit="quintal",
                frequency="monthly",
                horizon=1,
                passed_validation_gate=True,
                deployment_status="PROMOTED",
                created_at=now - timedelta(days=30 + i),
            )
        )
    for i in range(2):
        created.append(
            ForecastModelVersion(
                model_name="naive",
                model_version=f"validated-{i}",
                commodity_name="Paddy",
                district=district,
                market_name="ALL",
                price_unit="quintal",
                frequency="monthly",
                horizon=1,
                passed_validation_gate=True,
                deployment_status="VALIDATED",
                created_at=now - timedelta(days=20 + i),
            )
        )
    for i in range(55):
        created.append(
            ForecastModelVersion(
                model_name="xgboost",
                model_version=f"rejected-{i}",
                commodity_name="Ginger (Green)",
                district=district,
                market_name="ALL",
                price_unit="quintal",
                frequency="monthly",
                horizon=1,
                passed_validation_gate=False,
                deployment_status="REJECTED",
                created_at=now - timedelta(minutes=i),
            )
        )

    db.add_all(created)
    db.commit()
    try:
        resp = client.get(f"/api/v1/models/status?district={district}")
        assert resp.status_code == 200
        body = resp.json()
        assert body["count"] == 60
        assert body["returned_count"] == 50
        assert body["promoted_count"] == 3
        assert body["validated_count"] == 2
        assert [m["deployment_status"] for m in body["models"][:3]] == [
            "PROMOTED",
            "PROMOTED",
            "PROMOTED",
        ]
        assert [m["deployment_status"] for m in body["models"][3:5]] == [
            "VALIDATED",
            "VALIDATED",
        ]

        filtered = client.get(
            f"/api/v1/models/status?district={district}&deployment_status=promoted"
        )
        assert filtered.status_code == 200
        fb = filtered.json()
        assert fb["count"] == 3
        assert fb["promoted_count"] == 3
        assert fb["validated_count"] == 0
        assert len(fb["models"]) == 3

        capped = client.get(f"/api/v1/models/status?district={district}&limit=2")
        assert capped.status_code == 200
        cb = capped.json()
        assert cb["count"] == 60
        assert cb["returned_count"] == 2
        assert cb["promoted_count"] == 3
        assert len(cb["models"]) == 2
    finally:
        for row in created:
            db.delete(row)
        db.commit()
        db.close()
