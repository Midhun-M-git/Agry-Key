"""Acceptance tests for Task 5: Typed Crop Outcome Capture & Predicted-vs-Actual Errors."""

from datetime import date
import uuid

from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality
from app.intelligence.decision.models import MissingDataStatus
from app.intelligence.decision.ranking_models import MCDAWeightConfig
from app.main import app
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import create_access_token
from app.schemas.profit_intelligence import CropOutcomeActuals
from app.services.cultivation_cost_service import COST_CATEGORIES


def _create_farmer_token() -> tuple[int, str]:
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:8]
        user = User(
            phone_number=f"+9199{abs(hash(uid)) % 100000000:08d}",
            full_name="Outcome Test Farmer",
            role=UserRole.FARMER,
        )
        db.add(user)
        db.commit()
        db.refresh(user)

        profile = FarmerProfile(
            user_id=user.id,
            state="Kerala",
            district="Palakkad",
        )
        db.add(profile)
        db.commit()
        db.refresh(profile)

        token = create_access_token(str(user.id))
        return profile.id, token
    finally:
        db.close()


def _predict_payload():
    return {
        "state": "Kerala",
        "district": "Palakkad",
        "farm_area": 1.0,
        "area_unit": "hectares",
        "season": "VIRIPPU",
        "crops": ["Paddy"],
        "marketable_yield_pct": 92.0,
        "farmer_prices_by_crop": {"Paddy": {"price": 2400.0, "unit": "quintal"}},
        "farmer_costs_by_crop": {
            "Paddy": [
                {"category": c, "amount": 2000.0, "unit": "INR/acre"}
                for c in COST_CATEGORIES
            ]
        },
        "use_regional_soil_estimate": False,
    }


def test_typed_crop_outcome_actuals_provenance_and_units():
    parsed, notes = CropOutcomeActuals.from_raw_actuals(
        {
            "actual_yield_t_ha": 4.8,
            "realised_price": 2650.0,
            "price_unit": "quintal",
            "actual_cost_inr": 65000.0,
            "post_harvest_loss_pct": 5.0,
            "actual_harvest_date": "2026-10-15",
            "market_name": "Palakkad APMC",
        }
    )
    assert notes == []
    assert parsed.data_quality == DataQuality.FARMER_PROVIDED
    assert parsed.source_id == "FARMER_PROVIDED"
    assert parsed.actual_yield_t_ha.value == pytest.approx(4.8)
    assert parsed.actual_yield_t_ha.unit == "t/ha"
    assert parsed.actual_yield_t_ha.missing_status == MissingDataStatus.AVAILABLE
    assert parsed.actual_realised_price_inr_per_tonne.value == pytest.approx(26500.0)
    assert parsed.actual_realised_price_inr_per_tonne.unit == "INR/t"
    assert parsed.actual_cost_inr.value == pytest.approx(65000.0)
    assert parsed.actual_cost_inr.unit == "INR"
    assert parsed.post_harvest_loss_pct.value == pytest.approx(5.0)
    assert parsed.actual_harvest_date == date(2026, 10, 15)
    assert parsed.market_name == "Palakkad APMC"

    empty_parsed, _ = CropOutcomeActuals.from_raw_actuals({"custom_note": "harvest ok"})
    assert empty_parsed.actual_yield_t_ha.value is None
    assert empty_parsed.actual_yield_t_ha.missing_status == MissingDataStatus.NOT_PROVIDED


def test_linked_outcome_returns_numeric_yield_and_price_errors():
    _, token = _create_farmer_token()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}
    weights_before = MCDAWeightConfig().model_dump()

    pred_res = client.post("/api/v1/profit/predict", json=_predict_payload(), headers=headers)
    assert pred_res.status_code == 200, pred_res.text
    pred_id = pred_res.json()["prediction_id"]

    # Linked typed/legacy payload -> numeric yield and price errors
    out_res = client.post(
        "/api/v1/profit/outcomes/compare",
        json={
            "prediction_id": pred_id,
            "crop_name": "Paddy",
            "actuals": {
                "actual_yield_t_ha": 4.2,
                "actual_realised_price_inr_per_tonne": 26000.0,
                "actual_cost_inr": 62000.0,
                "post_harvest_loss_pct": 6.5,
                "market_name": "Palakkad Mandi",
            },
        },
        headers=headers,
    )
    assert out_res.status_code == 200, out_res.text
    body = out_res.json()
    assert body["status"] == "available"
    assert body["prediction_id"] == pred_id
    assert body["yield_error"]["status"] == "available"
    assert isinstance(body["yield_error"]["absolute_error"], (int, float))
    assert isinstance(body["yield_error"]["percentage_error_pct"], (int, float))
    assert body["price_error"]["status"] == "available"
    # Predicted was 2400/quintal = 24000 INR/t; actual 26000 -> +2000 INR/t
    assert body["price_error"]["predicted"] == pytest.approx(24000.0, abs=1.0)
    assert body["price_error"]["actual"] == pytest.approx(26000.0, abs=1.0)
    assert body["price_error"]["absolute_error"] == pytest.approx(2000.0, abs=1.0)
    assert body["cost_variance"]["status"] == "available"

    # Also readable via GET /outcomes/{id}/comparison
    cmp_get = client.get(f"/api/v1/profit/outcomes/{body['id']}/comparison", headers=headers)
    assert cmp_get.status_code == 200
    assert cmp_get.json()["status"] == "available"

    # Capture-only invariant: MCDA weights did not mutate automatically
    assert MCDAWeightConfig().model_dump() == weights_before


def test_unlinked_outcome_returns_unavailable_never_zero_and_legacy_payload_returns_200():
    _, token = _create_farmer_token()
    client = TestClient(app)
    headers = {"Authorization": f"Bearer {token}"}

    # Unlinked outcome -> explicit unavailable status with reason, never 0
    unlinked = client.post(
        "/api/v1/profit/outcomes/compare",
        json={
            "prediction_id": None,
            "crop_name": "Paddy",
            "actuals": {
                "actual_yield_t_ha": 4.0,
                "actual_realised_price_inr_per_tonne": 25000.0,
            },
        },
        headers=headers,
    )
    assert unlinked.status_code == 200, unlinked.text
    ub = unlinked.json()
    assert ub["status"] == "unavailable"
    assert ub["reason"]
    assert ub["yield_error"] is None
    assert ub["price_error"] is None
    assert ub["cost_variance"] is None

    # Legacy payload using arbitrary actuals keys on /outcomes/compare returns HTTP 200
    # and on /outcomes continues returning HTTP 201 cleanly
    legacy_compare = client.post(
        "/api/v1/profit/outcomes/compare",
        json={
            "crop_name": "Paddy",
            "actuals": {"legacy_field_alpha": "sold locally", "net_profit_inr": 12000.0},
        },
        headers=headers,
    )
    assert legacy_compare.status_code == 200, legacy_compare.text
    assert legacy_compare.json()["status"] == "unavailable"

    legacy_post = client.post(
        "/api/v1/profit/outcomes",
        json={
            "crop_name": "Paddy",
            "actuals": {"legacy_field_alpha": "sold locally", "net_profit_inr": 12000.0},
        },
        headers=headers,
    )
    assert legacy_post.status_code == 201, legacy_post.text
