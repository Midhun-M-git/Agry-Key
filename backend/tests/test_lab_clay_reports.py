import asyncio
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.database import SessionLocal
from app.intelligence.ingestion.soil_ingestor import soil_ingestor
from app.intelligence.processing.evidence import today_ist
from app.main import app
from app.models.farm import AgriculturalPlot
from app.models.user import FarmerProfile, User
from app.routers.auth import get_current_user
from app.schemas.soil import SoilReportCreate
from app.services.farm_telemetry import collect_telemetry, screening_soil


def sample(**updates):
    return dict(dict(farmer_profile_id=1, plot_id=1, ph_level=6.2, testing_lab_name="Fixture lab",
                     issue_date=today_ist().isoformat(), organic_carbon_percent=1.4, clay_percent=25), **updates)


@pytest.mark.parametrize("updates", [
    dict(plot_id=None), dict(issue_date=None), dict(testing_lab_name="  "),
    dict(clay_percent=-1), dict(clay_percent=101), dict(clay_percent=True),
    dict(organic_carbon_percent=101), dict(organic_carbon_percent=-1),
    dict(organic_carbon_percent=False), dict(ph_level=True),
])
def test_invalid_lab_values(updates):
    with pytest.raises(ValidationError):
        SoilReportCreate(**sample(**updates))


@pytest.mark.parametrize("age", [None, -1, 366])
def test_old_undated_or_future_card_cannot_replace_grid(age):
    day = (today_ist() - timedelta(days=age)).isoformat() if age is not None else None
    if day:
        with pytest.raises(ValidationError):
            SoilReportCreate(**sample(issue_date=day))
    grid = {"ph_level": 7}
    evidence = dict(status="AVAILABLE", is_plot_specific=True, source_classification="FARMER_LABORATORY",
                    observation_date=day, ph_level=6.2, clay_percent=25)
    assert screening_soil(grid, evidence) == (grid, {})


def test_legacy_report_and_boundary_values():
    legacy = SoilReportCreate(**sample(issue_date=None, plot_id=None, clay_percent=None, organic_carbon_percent="1.2"))
    assert legacy.clay_percent is None and legacy.organic_carbon_percent == 1.2
    for value in [0, 100]:
        assert SoilReportCreate(**sample(clay_percent=value,
            issue_date=(today_ist() - timedelta(days=365)).isoformat())).clay_percent == value


def test_report_roundtrip_and_offline_screening(monkeypatch):
    with SessionLocal() as db:
        def account():
            user = User(phone_number=str(uuid4().int)[:12], full_name="Test farmer", role="FARMER")
            db.add(user)
            db.flush()
            farmer = FarmerProfile(user_id=user.id, state="Kerala", district="Palakkad")
            db.add(farmer)
            db.flush()
            plot = AgriculturalPlot(farmer_profile_id=farmer.id, plot_name="Test", acreage=1,
                                    farmer_confirmed=True, soil_type="UNKNOWN", water_source="UNKNOWN")
            db.add(plot)
            db.flush()
            return user.id, farmer.id, plot.id
        uid, fid, pid = account()
        _, other_fid, other_pid = account()
        db.commit()
        monkeypatch.setitem(app.dependency_overrides, get_current_user, lambda: SimpleNamespace(id=uid))
        client = TestClient(app)
        url = "/api/v1/soil/report"
        for profile, plot in [(fid, other_pid), (other_fid, other_pid)]:
            assert client.post(url, json=sample(farmer_profile_id=profile, plot_id=plot)).status_code == 404
        response = client.post(url, json=sample(farmer_profile_id=fid, plot_id=pid))
        assert response.status_code == 201, response.text
        assert response.json()["clay_percent"] == 25
        assert client.get(url, params={"farmer_profile_id":fid}).json()["reports"][0]["clay_percent"] == 25
        evidence = soil_ingestor.resolve_soil_with_provenance(
            db, farmer_profile_id=fid, plot_id=pid, state="Kerala", district="Palakkad")
        assert evidence["data_quality"] == "FARMER_PROVIDED"
        data = asyncio.run(collect_telemetry(None, None, "Kerala", "Palakkad", resolved_soil=evidence))
        assert data["screening_soil"]["clay_percent"] == 25
        assert data["screening_soil_sources"]["clay_percent"] == "FARMER_LABORATORY"
        assert data["soilgrids"] == {}
