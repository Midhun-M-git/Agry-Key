"""Tests for the Profit Intelligence vertical slice.

Covers: auth enforcement, farmer-scoped persistence, prediction history and
isolation, outcome recording with predicted-vs-actual deltas, and the
minimum-participant threshold on regional supply aggregates.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal
from app.main import app
from app.models.profit import (
    FarmerCropOutcome,
    ProfitPrediction,
    RegionalCropIntention,
)
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import create_access_token


_TEST_PHONES = ("+919977660001", "+919977660002", "+919977660003")


def _cleanup(db) -> None:
    for phone in _TEST_PHONES:
        user = db.query(User).filter(User.phone_number == phone).first()
        if user is not None:
            if user.profile is not None:
                pid = user.profile.id
                # Children first: outcomes/predictions/intentions reference
                # farmer_profiles and block profile deletion on PostgreSQL.
                db.query(FarmerCropOutcome).filter(
                    FarmerCropOutcome.farmer_profile_id == pid
                ).delete(synchronize_session=False)
                db.query(ProfitPrediction).filter(
                    ProfitPrediction.farmer_profile_id == pid
                ).delete(synchronize_session=False)
                db.query(RegionalCropIntention).filter(
                    RegionalCropIntention.farmer_profile_id == pid
                ).delete(synchronize_session=False)
            db.delete(user)
    db.commit()


@pytest.fixture()
def profit_actors():
    db = SessionLocal()
    try:
        _cleanup(db)
        farmer_a = User(phone_number="+919977660001", full_name="Profit Farmer A", role=UserRole.FARMER)
        farmer_b = User(phone_number="+919977660002", full_name="Profit Farmer B", role=UserRole.FARMER)
        admin_u = User(phone_number="+919977660003", full_name="Profit Admin", role=UserRole.ADMIN)
        db.add_all([farmer_a, farmer_b, admin_u])
        db.flush()
        prof_a = FarmerProfile(user_id=farmer_a.id, state="Kerala", district="Palakkad")
        prof_b = FarmerProfile(user_id=farmer_b.id, state="Kerala", district="Palakkad")
        admin_prof = FarmerProfile(user_id=admin_u.id, state="Kerala", district="Palakkad")
        db.add_all([prof_a, prof_b, admin_prof])
        db.commit()
        yield {
            "profile_a_id": prof_a.id,
            "profile_b_id": prof_b.id,
            "admin_profile_id": admin_prof.id,
            "token_a": create_access_token(str(farmer_a.id)),
            "token_b": create_access_token(str(farmer_b.id)),
        }
    finally:
        db.rollback()
        _cleanup(db)
        db.close()


def _headers(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _predict_payload(**overrides: Any) -> Dict[str, Any]:
    payload: Dict[str, Any] = {
        "state": "Kerala",
        "district": "Palakkad",
        "taluk": "Alathur",
        "farm_area": 2.0,
        "area_unit": "acres",
        "season": "Kharif",
        "crops": ["Paddy"],
        "budget_inr": 100000.0,
        "risk_tolerance": "MEDIUM",
    }
    payload.update(overrides)
    return payload


def test_predict_requires_authentication():
    client = TestClient(app)
    res = client.post("/api/v1/profit/predict", json=_predict_payload())
    assert res.status_code == 401


def test_predict_persists_snapshot_and_history(profit_actors):
    client = TestClient(app)
    headers = _headers(profit_actors["token_a"])

    res = client.post("/api/v1/profit/predict", json=_predict_payload(), headers=headers)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "COMPLETED"
    assert body["prediction_id"]
    assert "comparison" in body and "recommendations" in body
    assert body["prediction_context"]["budget_inr"] == 100000.0
    ranked = body["comparison"].get("ranked_crops") or []
    for item in ranked:
        assert "budget_feasibility" in item

    # History lists the prediction for the owning farmer only.
    hist = client.get("/api/v1/profit/predictions", headers=headers)
    assert hist.status_code == 200
    ids = [p["id"] for p in hist.json()["predictions"]]
    assert body["prediction_id"] in ids

    detail = client.get(f"/api/v1/profit/predictions/{body['prediction_id']}", headers=headers)
    assert detail.status_code == 200
    assert detail.json()["id"] == body["prediction_id"]


def test_prediction_isolated_between_farmers(profit_actors):
    client = TestClient(app)
    res = client.post(
        "/api/v1/profit/predict",
        json=_predict_payload(),
        headers=_headers(profit_actors["token_a"]),
    )
    assert res.status_code == 200, res.text
    pred_id = res.json()["prediction_id"]

    # Farmer B cannot read farmer A's prediction.
    other = client.get(
        f"/api/v1/profit/predictions/{pred_id}",
        headers=_headers(profit_actors["token_b"]),
    )
    assert other.status_code == 404

    hist_b = client.get("/api/v1/profit/predictions", headers=_headers(profit_actors["token_b"]))
    assert all(p["id"] != pred_id for p in hist_b.json()["predictions"])


def test_outcome_recording_and_predicted_vs_actual(profit_actors):
    client = TestClient(app)
    headers = _headers(profit_actors["token_a"])

    res = client.post("/api/v1/profit/predict", json=_predict_payload(), headers=headers)
    assert res.status_code == 200, res.text
    pred_id = res.json()["prediction_id"]

    outcome = client.post(
        "/api/v1/profit/outcomes",
        json={
            "prediction_id": pred_id,
            "crop_name": "Paddy",
            "actuals": {
                "yield_kg": 4000.0,
                "revenue_inr": 95000.0,
                "total_cost_inr": 60000.0,
                "net_profit_inr": 35000.0,
            },
        },
        headers=headers,
    )
    assert outcome.status_code == 201, outcome.text
    assert outcome.json()["validation_status"] in ("SUBMITTED", "ANOMALY")

    cmp_res = client.get(f"/api/v1/profit/predictions/{pred_id}/outcomes", headers=headers)
    assert cmp_res.status_code == 200
    body = cmp_res.json()
    assert body["outcome_count"] == 1
    assert body["comparisons"][0]["crop_name"] == "Paddy"

    # Implausible actuals are flagged as anomalies, not silently accepted.
    bad = client.post(
        "/api/v1/profit/outcomes",
        json={
            "prediction_id": pred_id,
            "crop_name": "Paddy",
            "actuals": {"net_profit_inr": -500.0, "yield_kg": 999999999.0, "area_ha": 1.0},
        },
        headers=headers,
    )
    assert bad.status_code == 201
    assert bad.json()["validation_status"] == "ANOMALY"


def test_outcome_requires_own_prediction(profit_actors):
    client = TestClient(app)
    headers_a = _headers(profit_actors["token_a"])
    headers_b = _headers(profit_actors["token_b"])

    res = client.post("/api/v1/profit/predict", json=_predict_payload(), headers=headers_a)
    assert res.status_code == 200, res.text
    pred_id = res.json()["prediction_id"]

    # Farmer B cannot attach an outcome to farmer A's prediction.
    bad = client.post(
        "/api/v1/profit/outcomes",
        json={
            "prediction_id": pred_id,
            "crop_name": "Paddy",
            "actuals": {"net_profit_inr": 1000.0},
        },
        headers=headers_b,
    )
    assert bad.status_code == 404


def test_regional_supply_threshold_and_aggregation(profit_actors):
    """Only crops declared by >=5 distinct farmers are disclosed."""
    client = TestClient(app)
    db = SessionLocal()
    try:
        # One farmer declares paddy in a unique district -> withheld.
        db.add(
            RegionalCropIntention(
                farmer_profile_id=profit_actors["profile_a_id"],
                crop_id="paddy",
                crop_name="Paddy",
                state="Kerala",
                district="ThresholdTest",
                season="Kharif",
                area_ha=1.0,
            )
        )
        db.commit()

        res = client.get("/api/v1/profit/regional-supply", params={"district": "ThresholdTest"})
        assert res.status_code == 200
        body = res.json()
        assert body["crops"] == []
        assert body["withheld_below_threshold"] >= 1
        assert body["min_distinct_farmers_required"] == 5

        # Add four more distinct declaring farmers (reuse existing profiles +
        # synthetic extra profiles are not needed: create farmers directly).
        extra_ids = []
        for i in range(4):
            u = User(phone_number=f"+9199776610{i:02d}", full_name=f"Extra {i}", role=UserRole.FARMER)
            db.add(u)
            db.flush()
            p = FarmerProfile(user_id=u.id, state="Kerala", district="ThresholdTest")
            db.add(p)
            db.flush()
            extra_ids.append(p.id)
        for pid in extra_ids:
            db.add(
                RegionalCropIntention(
                    farmer_profile_id=pid,
                    crop_id="paddy",
                    crop_name="Paddy",
                    state="Kerala",
                    district="ThresholdTest",
                    season="Kharif",
                    area_ha=0.5,
                )
            )
        db.commit()

        res2 = client.get("/api/v1/profit/regional-supply", params={"district": "ThresholdTest"})
        assert res2.status_code == 200
        body2 = res2.json()
        paddy = [c for c in body2["crops"] if c["crop_id"] == "paddy"]
        assert paddy, body2
        assert paddy[0]["distinct_farmers"] == 5
        assert paddy[0]["declared_area_ha_total"] == pytest.approx(3.0)
        # Aggregates only — no farmer-level rows are exposed.
        assert "farmer_profile_id" not in paddy[0]
    finally:
        # Cleanup intentions and extra users.
        db.query(RegionalCropIntention).filter(
            RegionalCropIntention.district == "ThresholdTest"
        ).delete(synchronize_session=False)
        for i in range(4):
            phone = f"+9199776610{i:02d}"
            u = db.query(User).filter(User.phone_number == phone).first()
            if u is not None:
                db.delete(u)
        db.commit()
        db.close()


def test_share_regional_intention_upserts(profit_actors):
    client = TestClient(app)
    headers = _headers(profit_actors["token_a"])

    payload = _predict_payload(
        crops=["Paddy"],
        share_regional_intention=True,
        intended_crop="Paddy",
    )
    res = client.post("/api/v1/profit/predict", json=payload, headers=headers)
    assert res.status_code == 200, res.text
    assert res.json()["regional_intention_id"]

    # Second prediction updates the same intention row (unique constraint).
    res2 = client.post("/api/v1/profit/predict", json=payload, headers=headers)
    assert res2.status_code == 200, res2.text
    assert res2.json()["regional_intention_id"] == res.json()["regional_intention_id"]

    db = SessionLocal()
    try:
        count = (
            db.query(RegionalCropIntention)
            .filter(RegionalCropIntention.farmer_profile_id == profit_actors["profile_a_id"])
            .count()
        )
        assert count == 1
    finally:
        db.query(RegionalCropIntention).filter(
            RegionalCropIntention.farmer_profile_id == profit_actors["profile_a_id"]
        ).delete(synchronize_session=False)
        db.commit()
        db.close()
