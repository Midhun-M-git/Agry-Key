"""M6.4/M6.5 Tests: API endpoints, auth isolation, fuel-indexed cost wiring, and scheduler."""

from decimal import Decimal
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.core.security import create_access_token
from app.intelligence.ingestion.fuel_ingestor import fuel_ingestor
from app.main import app
from app.models.economics import FuelPriceIndex
from app.models.ingestion import DataQualityReport, IngestionRun
from app.models.user import FarmerProfile, User
from app.services.cultivation_cost_service import cultivation_cost_service


@pytest.fixture()
def client_and_user():
    db = SessionLocal()
    existing = db.query(User).filter(User.phone_number == "+919876500001").first()
    if existing:
        db.query(FarmerProfile).filter(FarmerProfile.user_id == existing.id).delete()
        db.delete(existing)
        db.commit()
    user = User(phone_number="+919876500001", full_name="M6 Farmer", role="FARMER")
    db.add(user)
    db.flush()
    profile = FarmerProfile(
        user_id=user.id,
        state="Kerala",
        district="Palakkad",
        latitude=10.7867,
        longitude=76.6547,
    )
    db.add(profile)
    db.commit()
    token = create_access_token(user.id)
    try:
        yield TestClient(app), token, db
    finally:
        db.query(FuelPriceIndex).delete()
        db.query(DataQualityReport).delete()
        db.query(IngestionRun).delete()
        db.query(FarmerProfile).filter(FarmerProfile.user_id == user.id).delete()
        db.query(User).filter(User.id == user.id).delete()
        db.commit()
        db.close()


def test_data_quality_and_models_endpoints(client_and_user):
    client, token, _ = client_and_user
    dq = client.get("/api/v1/data-quality/status")
    assert dq.status_code == 200
    body = dq.json()
    assert "crop_productions" in body["datasets"]
    assert "fuel_prices" in body["datasets"]
    assert "soil_spatial_estimates" in body["datasets"]

    fc = client.get("/api/v1/models/forecast?commodity=Paddy&district=Palakkad&frequency=daily&horizon=7")
    assert fc.status_code == 200
    assert fc.json()["status"] == "unavailable"

    ye = client.get("/api/v1/models/yield-evaluate?crop=Paddy&district=Palakkad")
    assert ye.status_code == 200
    assert ye.json()["status"] == "INSUFFICIENT_DATA"


def test_soil_resolve_requires_auth_and_uses_own_profile(client_and_user):
    client, token, db = client_and_user
    unauth = client.get("/api/v1/soil/resolve")
    assert unauth.status_code == 401

    # District-only profile without locality or SoilGrids cache must return INSUFFICIENT_DATA
    auth_unresolved = client.get("/api/v1/soil/resolve", headers={"Authorization": f"Bearer {token}"})
    assert auth_unresolved.status_code == 200
    assert auth_unresolved.json()["status"] == "INSUFFICIENT_DATA"

    # Once own profile specifies Kavassery / Alathur, matching official survey resolves as ESTIMATED
    owner = db.query(User).filter(User.phone_number == "+919876500001").first()
    profile = db.query(FarmerProfile).filter(FarmerProfile.user_id == owner.id).first()
    profile.sub_district = "Alathur"
    profile.village = "Kavassery"
    db.commit()

    auth = client.get("/api/v1/soil/resolve", headers={"Authorization": f"Bearer {token}"})
    assert auth.status_code == 200
    data = auth.json()
    assert data["status"] == "AVAILABLE"
    assert data["data_quality"] == "ESTIMATED"
    assert data["evidence_type"] == "SURVEYED"


def test_cultivation_cost_uses_fuel_price_index_when_mandi_distance_given(client_and_user):
    _, _, db = client_and_user
    fuel_ingestor.ingest_records(
        db,
        [
            {
                "state": "Kerala",
                "district": "Palakkad",
                "diesel_rate_per_liter": 96.50,
                "petrol_rate_per_liter": 107.00,
                "effective_date": "2026-12-01",
                "official_source": "PPAC Portal",
            }
        ],
    )
    res = cultivation_cost_service.estimate_cost(
        crop_name="Paddy",
        db=db,
        state="Kerala",
        district="Palakkad",
        area_acres=Decimal("1.0"),
        expected_yield_t_ha=3.0,
        mandi_distance_km=24.0,
        vehicle_efficiency_km_per_litre=12.0,
        vehicle_capacity_tonnes=2.0,
    )
    transport_item = next(c for c in res["estimated_costs"] if c["category"] == "transportation")
    assert transport_item["cost_per_acre_inr"] > 0
    assert "PPAC Portal" in (transport_item["metadata"].get("source") or "")
