from datetime import timedelta

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.models.climate import HistoricalClimateData, WeatherObservation
from app.models.economics import LabourRateIndex
from app.models.forecasting import ForecastModelVersion
from app.routers.models import router
from app.schemas.crops import FarmerCostItemInput
from app.services.cultivation_cost_service import cultivation_cost_service
from scripts.backfill_kerala_weather import START, backfill, stage_climate
from scripts.import_kerala_wages import stage_floors


@pytest.fixture
def db():
    engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def test_full_status_and_filtered_pages(db):
    for i, status in enumerate(["PROMOTED"] * 12 + ["VALIDATED"] * 10 + ["REJECTED"] * 74):
        db.add(ForecastModelVersion(model_name="naive", model_version=str(i),
                                    commodity_name="Banana", district="Thrissur" if i else "Palakkad",
                                    deployment_status=status))
    db.commit()
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_db] = lambda: db
    client = TestClient(app)
    first = client.get("/models/status").json()
    assert first["returned_count"] == 50 and first["count"] == first["total_count"] == 96
    assert (first["promoted_count"], first["validated_count"], first["rejected_count"]) == (12, 10, 74)
    second = client.get("/models/status?offset=50&limit=50").json()
    assert second["returned_count"] == 46 and second["count"] == second["total_count"] == 96
    assert len({r["id"] for r in first["models"] + second["models"]}) == 96
    empty = client.get("/models/status?district=palakkad&offset=1&limit=1").json()
    assert empty["models"] == [] and empty["total_count"] == empty["promoted_count"] == 1
    assert client.get("/models/status?limit=0").status_code == 422


def test_archive_resume_and_complete_climate(db, monkeypatch):
    calls = []

    def get(self, url, params):
        assert "archive-api.open-meteo.com" in url
        start, end = [START.fromisoformat(params[k]) for k in ("start_date", "end_date")]
        dates = [(start + timedelta(days=i)).isoformat() for i in range((end - start).days + 1)]
        calls.append(start)
        if len(calls) == 1:
            dates.pop()
        n = len(dates)
        return httpx.Response(200, request=httpx.Request("GET", url), json={
            "daily": {"time": dates, "precipitation_sum": [2] * n, "temperature_2m_min": [20] * n,
                      "temperature_2m_max": [30] * n, "temperature_2m_mean": [25] * n,
                      "et0_fao_evapotranspiration": [3] * n},
            "hourly": {"time": [d + "T00:00" for d in dates], "soil_moisture_0_to_7cm": [0.2] * n},
        })

    monkeypatch.setattr(httpx.Client, "get", get)
    assert backfill(db, "Palakkad") == 1806 and not calls
    assert backfill(db, "Palakkad", True) == 1
    with pytest.raises(ValueError):
        stage_climate(db, "Palakkad")
    assert backfill(db, "Palakkad", True) == 0
    assert backfill(db, "Palakkad", True) == 0
    assert len(calls) == 6 and calls[-1] == START
    assert db.query(WeatherObservation.dedupe_key).distinct().count() == 1806
    for _ in range(2):
        stage_climate(db, "Palakkad")
        db.commit()
    assert db.query(HistoricalClimateData).count() == 12
    feb = db.query(HistoricalClimateData).filter_by(month=2).one()
    assert feb.observation_count == 113 and feb.avg_monthly_rainfall_mm == 56.5
    assert feb.avg_rainfall_mm_20yr is feb.drought_risk_score is None
    db.query(WeatherObservation).filter_by(observation_date=START).one().validation_status = "FLAGGED"
    with pytest.raises(ValueError):
        stage_climate(db, "Palakkad")


def test_floor_is_reference_only(db):
    assert stage_floors(db) == 4
    db.commit()
    assert stage_floors(db) == 0
    rates = db.query(LabourRateIndex).filter_by(classification="OFFICIAL_STATUTORY_FLOOR").all()
    assert {(r.rate_per_day_inr, r.rate_per_hour_inr) for r in rates} == {
        (830, None), (710, None), (None, 170), (None, 160)}
    with pytest.raises(ValueError):
        FarmerCostItemInput(category="labour")
    wage = FarmerCostItemInput(category="labour", amount=950, unit="INR/day")
    estimate = cultivation_cost_service.estimate_cost
    with pytest.raises(ValueError, match="person_days_per_acre"):
        estimate(crop_name="Banana", db=db, farmer_costs=[wage.model_dump()])
    wage.person_days_per_acre = 2.5
    result = estimate(crop_name="Banana", db=db, farmer_costs=[wage.model_dump()])
    labour = next(x for x in result["expense_breakdown"] if x["category"] == "labour")
    assert labour["status"] == "FARMER_PROVIDED"
    assert labour["cost_per_acre_inr"] == 2375
    without_days = estimate(crop_name="Banana", db=db)
    missing = next(x for x in without_days["expense_breakdown"] if x["category"] == "labour")
    assert missing["cost_per_acre_inr"] is None
