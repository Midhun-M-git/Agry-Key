"""Regression tests for /api/v1/market/fuel DB fallback and truthful provenance."""

from datetime import date, datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.economics import FuelPriceIndex

client = TestClient(app)


def test_market_fuel_returns_live_quote_when_available():
    live_quote = {
        "petrol_rate_per_liter": 106.2,
        "diesel_rate_per_liter": 95.1,
        "source": "BankBazaar",
        "official": False,
        "effective_date": "2026-12-16",
        "status": "AVAILABLE",
        "geographic_resolution": "DISTRICT",
    }
    with patch(
        "app.routers.market.regional_rates",
        new=AsyncMock(return_value=live_quote),
    ):
        resp = client.get("/api/v1/market/fuel?district=Palakkad&state=Kerala")
    assert resp.status_code == 200
    assert resp.json() == live_quote


def test_market_fuel_falls_back_to_newest_db_row_with_truthful_official_flag():
    db = SessionLocal()
    now = datetime.now(timezone.utc)
    older = FuelPriceIndex(
        state="TestFuelState",
        district="TestFuelPalakkad",
        petrol_rate_per_liter=100.0,
        diesel_rate_per_liter=90.0,
        effective_date=date(2025, 1, 1),
        official_source="PPAC Portal",
        data_quality="HISTORICAL",
        updated_at=now,
        dedupe_key="test-mkt-fuel-older",
    )
    newer = FuelPriceIndex(
        state="TestFuelState",
        district="TestFuelPalakkad",
        petrol_rate_per_liter=106.5,
        diesel_rate_per_liter=95.4,
        effective_date=date(2026, 12, 16),
        official_source="BankBazaar",
        data_quality="HISTORICAL",
        updated_at=now - timedelta(days=1),
        dedupe_key="test-mkt-fuel-newer",
    )
    state_row = FuelPriceIndex(
        state="TestFuelStateOnly",
        district="OtherCity",
        petrol_rate_per_liter=105.0,
        diesel_rate_per_liter=94.0,
        effective_date=date(2026, 12, 10),
        official_source="PPAC Portal",
        data_quality="HISTORICAL",
        updated_at=now,
        dedupe_key="test-mkt-fuel-state",
    )
    db.add_all([older, newer, state_row])
    db.commit()
    try:
        with patch(
            "app.routers.market.regional_rates",
            new=AsyncMock(return_value={"status": "UNAVAILABLE"}),
        ):
            dist_resp = client.get(
                "/api/v1/market/fuel?district=TestFuelPalakkad&state=TestFuelState"
            )
            state_resp = client.get(
                "/api/v1/market/fuel?district=MissingCity&state=TestFuelStateOnly"
            )
            empty_resp = client.get(
                "/api/v1/market/fuel?district=NoSuchPlace&state=NoSuchState"
            )

        assert dist_resp.status_code == 200
        d = dist_resp.json()
        assert d["status"] == "AVAILABLE"
        assert d["petrol_rate_per_liter"] == 106.5
        assert d["diesel_rate_per_liter"] == 95.4
        assert d["effective_date"] == "2026-12-16"
        assert d["source"] == "BankBazaar"
        assert d["official"] is False
        assert d["is_live"] is False
        assert d["geographic_resolution"] == "DISTRICT"

        assert state_resp.status_code == 200
        s = state_resp.json()
        assert s["status"] == "AVAILABLE"
        assert s["official"] is True
        assert s["geographic_resolution"] == "STATE"
        assert s["is_live"] is False

        assert empty_resp.status_code == 200
        assert empty_resp.json() == {"status": "UNAVAILABLE"}
    finally:
        db.delete(older)
        db.delete(newer)
        db.delete(state_row)
        db.commit()
        db.close()
