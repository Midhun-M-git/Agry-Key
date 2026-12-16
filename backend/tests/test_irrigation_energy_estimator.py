"""Tests for the physics-based irrigation water & pumping energy scenario estimator."""

from datetime import date, datetime, timezone
import uuid

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.climate import WeatherObservation
from app.models.economics import FuelPriceIndex
from app.services.irrigation_energy_estimator import estimate_irrigation_energy

client = TestClient(app)


def test_missing_weather_fails_closed_as_unavailable():
    res = estimate_irrigation_energy(
        area_hectares=1.0,
        crop_kc=1.0,
        irrigation_method="DRIP",
        pump_type="ELECTRIC",
        lift_head_m=20.0,
    )
    assert res["status"] == "unavailable"
    assert res["provenance"] == "ESTIMATED"
    assert res["is_actual_bill"] is False
    assert "et0_mm_total" in res["missing_inputs"]
    assert "rainfall_mm_total" in res["missing_inputs"]


def test_rainfed_returns_zero_pumping_energy():
    res = estimate_irrigation_energy(
        area_acres=1.0,
        crop_kc=1.05,
        irrigation_method="RAINFED",
        pump_type="NONE",
        et0_mm_total=400.0,
        rainfall_mm_total=300.0,
    )
    assert res["status"] == "ok"
    assert res["is_actual_bill"] is False
    assert res["energy_kwh_mid"] == 0.0
    assert res["energy_cost_inr_mid"] == 0.0


def test_missing_head_returns_partial_water_only():
    res = estimate_irrigation_energy(
        area_hectares=1.0,
        crop_kc=1.0,
        irrigation_method="DRIP",
        pump_type="ELECTRIC",
        et0_mm_total=500.0,
        rainfall_mm_total=200.0,
    )
    assert res["status"] == "partial"
    assert res["gross_water_m3_mid"] > 0
    assert res["energy_kwh_mid"] is None
    assert res["missing_inputs"] == ["lift_head_m"]


def test_electric_missing_tariff_returns_kwh_and_fails_closed_on_cost():
    res = estimate_irrigation_energy(
        area_hectares=1.0,
        crop_kc=1.0,
        irrigation_method="DRIP",
        pump_type="ELECTRIC",
        lift_head_m=30.0,
        et0_mm_total=500.0,
        rainfall_mm_total=200.0,
        irrigation_efficiency=0.90,
        pump_efficiency=0.55,
    )
    assert res["status"] == "partial"
    assert res["cost_status"] == "unavailable"
    assert res["energy_cost_inr_mid"] is None
    assert res["missing_inputs"] == ["tariff_inr_per_kwh"]
    # net = 500 - 0.75*200 = 350 mm -> 3500 m3 / 0.90 = 3888.89 m3
    expected_v = 3500.0 / 0.90
    expected_kwh = (1000.0 * 9.80665 * expected_v * 30.0) / (3_600_000.0 * 0.55)
    assert abs(res["energy_kwh_mid"] - expected_kwh) < 0.05


def test_electric_with_explicit_tariff_and_fixed_charge_returns_range():
    res = estimate_irrigation_energy(
        area_hectares=1.0,
        crop_kc=1.0,
        irrigation_method="FLOOD",
        pump_type="ELECTRIC",
        lift_head_m=20.0,
        et0_mm_total=450.0,
        rainfall_mm_total=100.0,
        tariff_inr_per_kwh=2.50,
        fixed_charges_inr=120.0,
    )
    assert res["status"] == "ok"
    assert res["cost_status"] == "estimated_with_fixed"
    assert res["energy_cost_inr_low"] < res["energy_cost_inr_mid"] < res["energy_cost_inr_high"]
    assert res["is_actual_bill"] is False


def test_endpoint_uses_db_weather_and_diesel_when_caller_omits_totals():
    uid = uuid.uuid4().hex[:6]
    dist = f"EstDist-{uid}"
    with SessionLocal() as db:
        db.add(WeatherObservation(
            state="Kerala",
            district=dist,
            latitude=10.78,
            longitude=76.65,
            spatial_precision="DISTRICT_CENTROID",
            observation_date=date(2026, 12, 1),
            observation_type="HISTORICAL_DAILY",
            rainfall_mm=2.0,
            et0_evapotranspiration_mm=5.0,
            source_name="TestOpenMeteo",
            data_quality="HISTORICAL",
            validation_status="VALID",
            dedupe_key=f"irr-w-{uid}",
            fetched_at=datetime.now(timezone.utc),
        ))
        db.add(FuelPriceIndex(
            state="Kerala",
            district=dist,
            diesel_rate_per_liter=100.0,
            petrol_rate_per_liter=110.0,
            effective_date=date(2026, 12, 10),
            official_source="TestFuel",
            data_quality="HISTORICAL",
            dedupe_key=f"irr-f-{uid}",
        ))
        db.commit()

    resp = client.post("/api/v1/services/irrigation-energy-estimate", json={
        "area_hectares": 1.0,
        "crop_kc": 1.0,
        "irrigation_method": "SPRINKLER",
        "pump_type": "DIESEL",
        "lift_head_m": 25.0,
        "district": dist,
        "start_date": "2026-12-01",
        "end_date": "2026-12-01",
    })
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["cost_status"] == "estimated_diesel_only"
    assert body["is_actual_bill"] is False
    assert body["energy_cost_inr_mid"] > 0
    assert "weather_observations" in body["assumptions"]["weather_source"]
    assert "fuel_price_index" in body["assumptions"]["fuel_source"]
