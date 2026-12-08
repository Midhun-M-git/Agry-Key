"""Regression tests enforcing P0 authorization on /crops/suitability and /crops/estimate-yield."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional

from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal
from app.main import app
from app.models.soil import FarmerSoilHealthCard
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import create_access_token
from app.services.agricultural_data_service import agricultural_data_service


_TEST_PHONES = ("+919988770001", "+919988770002", "+919988770003", "+919988770004")


def _cleanup_users(db) -> None:
    for phone in _TEST_PHONES:
        user = db.query(User).filter(User.phone_number == phone).first()
        if user is not None:
            if user.profile is not None:
                db.query(FarmerSoilHealthCard).filter(
                    FarmerSoilHealthCard.farmer_profile_id == user.profile.id
                ).delete(synchronize_session=False)
            db.delete(user)
    db.commit()


@pytest.fixture()
def crop_auth_actors():
    db = SessionLocal()
    try:
        _cleanup_users(db)

        farmer_a = User(phone_number="+919988770001", full_name="Farmer A", role=UserRole.FARMER)
        farmer_b = User(phone_number="+919988770002", full_name="Farmer B", role=UserRole.FARMER)
        admin_u = User(phone_number="+919988770003", full_name="Admin User", role=UserRole.ADMIN)
        buyer_u = User(phone_number="+919988770004", full_name="Buyer User", role=UserRole.BUYER)
        db.add_all([farmer_a, farmer_b, admin_u, buyer_u])
        db.flush()

        prof_a = FarmerProfile(user_id=farmer_a.id, state="Kerala", district="Palakkad")
        prof_b = FarmerProfile(user_id=farmer_b.id, state="Kerala", district="Palakkad")
        db.add_all([prof_a, prof_b])
        db.flush()

        shc_a = FarmerSoilHealthCard(
            farmer_profile_id=prof_a.id,
            ph_level=5.3,
            organic_carbon_percent=0.82,
            nitrogen_status="HIGH",
            phosphorus_status="MEDIUM",
            potassium_status="HIGH",
            testing_lab_name="SecretLab-FarmerA",
            issue_date=datetime.now(timezone.utc),
        )
        shc_b = FarmerSoilHealthCard(
            farmer_profile_id=prof_b.id,
            ph_level=8.6,
            organic_carbon_percent=0.22,
            nitrogen_status="LOW",
            phosphorus_status="LOW",
            potassium_status="LOW",
            testing_lab_name="SecretLab-FarmerB",
            issue_date=datetime.now(timezone.utc),
        )
        db.add_all([shc_a, shc_b])
        db.commit()

        yield {
            "profile_a_id": prof_a.id,
            "profile_b_id": prof_b.id,
            "token_a": create_access_token(str(farmer_a.id)),
            "token_b": create_access_token(str(farmer_b.id)),
            "token_admin": create_access_token(str(admin_u.id)),
            "token_buyer": create_access_token(str(buyer_u.id)),
        }
    finally:
        db.rollback()
        _cleanup_users(db)
        db.close()


def _install_context_spy(monkeypatch: pytest.MonkeyPatch) -> List[Optional[int]]:
    queried_profile_ids: List[Optional[int]] = []
    orig_resolve = agricultural_data_service.resolve_environmental_context

    def _spy_resolve(*args, **kwargs):
        queried_profile_ids.append(kwargs.get("farmer_profile_id"))
        return orig_resolve(*args, **kwargs)

    monkeypatch.setattr(agricultural_data_service, "resolve_environmental_context", _spy_resolve)
    return queried_profile_ids


def test_anonymous_public_suitability_and_yield_preserve_regional_without_shc(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)

    # 1. Anonymous regional suitability without farmer_profile_id works & never queries SHC
    suit_res = client.get(
        "/api/v1/crops/suitability",
        params={
            "state": "Kerala",
            "district": "Palakkad",
            "taluk": "Alathur",
            "use_regional_soil_estimate": "true",
            "crop": "Paddy",
        },
    )
    assert suit_res.status_code == 200
    body = suit_res.json()
    assert queried_ids[-1] is None
    assert "SecretLab-FarmerA" not in str(body)
    assert "SecretLab-FarmerB" not in str(body)

    # 2. Anonymous regional yield estimation without farmer_profile_id works with caller inputs
    yield_res = client.post(
        "/api/v1/crops/estimate-yield",
        json={
            "crop_name": "Paddy",
            "state": "Kerala",
            "district": "Palakkad",
            "soil_ph": 6.2,
            "area_ha": 1.0,
        },
    )
    assert yield_res.status_code == 200
    assert queried_ids[-1] is None


def test_anonymous_with_farmer_profile_id_rejected_401_no_shc_lookup(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)
    prof_b = crop_auth_actors["profile_b_id"]

    r1 = client.get("/api/v1/crops/suitability", params={"farmer_profile_id": prof_b})
    assert r1.status_code == 401
    assert "SecretLab-FarmerB" not in r1.text

    r2 = client.post(
        "/api/v1/crops/estimate-yield",
        json={"crop_name": "Paddy", "farmer_profile_id": prof_b},
    )
    assert r2.status_code == 401
    assert queried_ids == []


def test_authenticated_farmer_uses_own_shc_and_is_blocked_from_other_farmer(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)
    prof_a = crop_auth_actors["profile_a_id"]
    prof_b = crop_auth_actors["profile_b_id"]
    headers_a = {"Authorization": f"Bearer {crop_auth_actors['token_a']}"}

    # 1. Farmer A omitting farmer_profile_id -> server derives profile_a_id cleanly
    own_implicit = client.get("/api/v1/crops/suitability", headers=headers_a, params={"crop": "Paddy"})
    assert own_implicit.status_code == 200
    assert queried_ids[-1] == prof_a
    own_data = own_implicit.json()
    assert own_data["resolved_context"]["soil_ph"] == pytest.approx(5.3)
    assert own_data["input_provenance"]["soil_ph"] == "SHC_LAB:SecretLab-FarmerA"
    assert "SecretLab-FarmerB" not in str(own_data)

    # 2. Farmer A passing own farmer_profile_id -> allowed for both suitability and yield
    own_explicit = client.get(
        "/api/v1/crops/suitability",
        headers=headers_a,
        params={"farmer_profile_id": prof_a, "crop": "Paddy"},
    )
    assert own_explicit.status_code == 200
    assert queried_ids[-1] == prof_a

    own_yield = client.post(
        "/api/v1/crops/estimate-yield",
        headers=headers_a,
        json={"crop_name": "Paddy", "farmer_profile_id": prof_a, "area_ha": 1.0},
    )
    assert own_yield.status_code == 200
    assert queried_ids[-1] == prof_a

    # 3. Farmer A attempting Farmer B's profile ID -> 403 Forbidden and ZERO SHC lookup
    calls_before_attack = len(queried_ids)
    idor_suit = client.get(
        "/api/v1/crops/suitability",
        headers=headers_a,
        params={"farmer_profile_id": prof_b},
    )
    assert idor_suit.status_code == 403
    assert "SecretLab-FarmerB" not in idor_suit.text

    idor_yield = client.post(
        "/api/v1/crops/estimate-yield",
        headers=headers_a,
        json={"crop_name": "Paddy", "farmer_profile_id": prof_b},
    )
    assert idor_yield.status_code == 403
    assert len(queried_ids) == calls_before_attack


def test_admin_and_buyer_denied_cross_farmer_shc_access(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)
    prof_b = crop_auth_actors["profile_b_id"]
    headers_admin = {"Authorization": f"Bearer {crop_auth_actors['token_admin']}"}
    headers_buyer = {"Authorization": f"Bearer {crop_auth_actors['token_buyer']}"}

    # Explicit policy: ADMIN cannot read another farmer's private SHC via farmer_profile_id
    admin_suit = client.get(
        "/api/v1/crops/suitability",
        headers=headers_admin,
        params={"farmer_profile_id": prof_b},
    )
    assert admin_suit.status_code == 403
    assert "SecretLab-FarmerB" not in admin_suit.text

    admin_yield = client.post(
        "/api/v1/crops/estimate-yield",
        headers=headers_admin,
        json={"crop_name": "Paddy", "farmer_profile_id": prof_b},
    )
    assert admin_yield.status_code == 403
    assert queried_ids == []

    # Admin without farmer_profile_id falls back cleanly to public regional mode (no cross-farmer SHC)
    admin_public = client.get(
        "/api/v1/crops/suitability",
        headers=headers_admin,
        params={"crop": "Paddy"},
    )
    assert admin_public.status_code == 200
    assert queried_ids[-1] is None

    # Buyer attempting farmer_profile_id is rejected 403
    buyer_suit = client.get(
        "/api/v1/crops/suitability",
        headers=headers_buyer,
        params={"farmer_profile_id": prof_b},
    )
    assert buyer_suit.status_code == 403
