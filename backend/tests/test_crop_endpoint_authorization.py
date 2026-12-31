"""Regression tests enforcing P0 authorization on /crops/suitability and /crops/estimate-yield."""

from __future__ import annotations

import re
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterator, List, Optional

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import event

from app.core.database import SessionLocal, engine
from app.main import app
from app.models.soil import FarmerSoilHealthCard
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import create_access_token
from app.services.agricultural_data_service import agricultural_data_service


def _assert_no_other_ph(body):
    # Ignore only ISO timestamps (for example 02:32:58.608791+00:00).
    # Retain measurements and free-text reasons, including numeric JSON 8.6.
    fields = re.sub(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})?', '', body)
    assert not re.search(r'(?<![\d.])8\.60*(?!\d)', fields)


def test_other_ph_check_keeps_values_and_excludes_timestamps():
    _assert_no_other_ph('{"time":"2026-12-31T02:32:58.608791+00:00"}')
    for value in ('{"soil_ph":8.6}', 'Alkaline soil pH 8.60.'):
        with pytest.raises(AssertionError):
            _assert_no_other_ph(value)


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
            "token_expired_b": create_access_token(
                str(farmer_b.id), expires_delta=timedelta(minutes=-5)
            ),
            "token_invalid": "not-a-valid-jwt-token",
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


@contextmanager
def _track_shc_sql_queries() -> Iterator[List[Dict[str, Any]]]:
    """Capture actual SQL statements targeting farmer_soil_health_cards."""
    captured: List[Dict[str, Any]] = []

    def _before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        if "farmer_soil_health_cards" in statement.lower():
            captured.append({"statement": statement, "parameters": parameters})

    event.listen(engine, "before_cursor_execute", _before_cursor_execute)
    try:
        yield captured
    finally:
        event.remove(engine, "before_cursor_execute", _before_cursor_execute)


def _extract_profile_id_param(parameters: Any) -> Optional[int]:
    if isinstance(parameters, dict):
        for key, value in parameters.items():
            if "farmer_profile_id" in str(key):
                return value
        return None
    if isinstance(parameters, (tuple, list)) and parameters:
        return parameters[0]
    return None


def _assert_shc_sql_for_profile(sql_calls: List[Dict[str, Any]], expected_profile_id: int) -> None:
    assert len(sql_calls) == 1
    call = sql_calls[0]
    assert "farmer_soil_health_cards.farmer_profile_id" in call["statement"]
    assert _extract_profile_id_param(call["parameters"]) == expected_profile_id


def test_anonymous_public_suitability_and_yield_preserve_regional_without_shc(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)

    with _track_shc_sql_queries() as shc_sql:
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
        assert shc_sql == []


def test_anonymous_with_farmer_profile_id_rejected_401_no_shc_lookup(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)
    prof_b = crop_auth_actors["profile_b_id"]

    with _track_shc_sql_queries() as shc_sql:
        r1 = client.get("/api/v1/crops/suitability", params={"farmer_profile_id": prof_b})
        assert r1.status_code == 401
        assert r1.headers.get("www-authenticate") == "Bearer"
        assert "SecretLab-FarmerB" not in r1.text

        r2 = client.post(
            "/api/v1/crops/estimate-yield",
            json={"crop_name": "Paddy", "farmer_profile_id": prof_b},
        )
        assert r2.status_code == 401
        assert r2.headers.get("www-authenticate") == "Bearer"
        assert queried_ids == []
        assert shc_sql == []


@pytest.mark.parametrize("token_key", ["token_invalid", "token_expired_b"])
def test_invalid_and_expired_bearer_tokens_on_both_endpoints(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
    token_key: str,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)
    prof_b = crop_auth_actors["profile_b_id"]
    bad_headers = {"Authorization": f"Bearer {crop_auth_actors[token_key]}"}

    with _track_shc_sql_queries() as shc_sql:
        # 1. Without farmer_profile_id -> public regional behavior remains available, no SHC lookup
        suit_public = client.get(
            "/api/v1/crops/suitability",
            headers=bad_headers,
            params={
                "state": "Kerala",
                "district": "Palakkad",
                "taluk": "Alathur",
                "use_regional_soil_estimate": "true",
                "crop": "Paddy",
            },
        )
        assert suit_public.status_code == 200
        assert queried_ids[-1] is None
        assert "SecretLab-FarmerB" not in suit_public.text
        assert suit_public.json()["resolved_context"]["soil_ph"] != pytest.approx(8.6)

        yield_public = client.post(
            "/api/v1/crops/estimate-yield",
            headers=bad_headers,
            json={
                "crop_name": "Paddy",
                "state": "Kerala",
                "district": "Palakkad",
                "soil_ph": 6.2,
                "area_ha": 1.0,
            },
        )
        assert yield_public.status_code == 200
        assert queried_ids[-1] is None
        assert "SecretLab-FarmerB" not in yield_public.text
        _assert_no_other_ph(yield_public.text)
        assert shc_sql == []

        # 2. With explicit farmer_profile_id -> rejected 401 with zero SHC lookup on both endpoints
        calls_before = len(queried_ids)
        suit_priv = client.get(
            "/api/v1/crops/suitability",
            headers=bad_headers,
            params={"farmer_profile_id": prof_b},
        )
        assert suit_priv.status_code == 401
        assert suit_priv.headers.get("www-authenticate") == "Bearer"
        assert "SecretLab-FarmerB" not in suit_priv.text

        yield_priv = client.post(
            "/api/v1/crops/estimate-yield",
            headers=bad_headers,
            json={"crop_name": "Paddy", "farmer_profile_id": prof_b},
        )
        assert yield_priv.status_code == 401
        assert yield_priv.headers.get("www-authenticate") == "Bearer"
        assert "SecretLab-FarmerB" not in yield_priv.text
        assert len(queried_ids) == calls_before
        assert shc_sql == []


def test_authenticated_farmer_uses_own_shc_and_is_blocked_from_other_farmer(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)
    prof_a = crop_auth_actors["profile_a_id"]
    prof_b = crop_auth_actors["profile_b_id"]
    headers_a = {"Authorization": f"Bearer {crop_auth_actors['token_a']}"}

    # 1. Farmer A omitting farmer_profile_id -> server derives profile_a_id & executes SHC query for prof_a
    with _track_shc_sql_queries() as shc_sql:
        own_implicit = client.get("/api/v1/crops/suitability", headers=headers_a, params={"crop": "Paddy"})
    assert own_implicit.status_code == 200
    assert queried_ids[-1] == prof_a
    _assert_shc_sql_for_profile(shc_sql, prof_a)
    own_data = own_implicit.json()
    assert own_data["resolved_context"]["soil_ph"] == pytest.approx(5.3)
    assert own_data["input_provenance"]["soil_ph"] == "SHC_LAB:SecretLab-FarmerA"
    assert "SecretLab-FarmerB" not in str(own_data)

    # 2. Farmer A passing own farmer_profile_id -> allowed for both suitability and yield
    with _track_shc_sql_queries() as shc_sql_suit:
        own_explicit = client.get(
            "/api/v1/crops/suitability",
            headers=headers_a,
            params={"farmer_profile_id": prof_a, "crop": "Paddy"},
        )
    assert own_explicit.status_code == 200
    assert queried_ids[-1] == prof_a
    _assert_shc_sql_for_profile(shc_sql_suit, prof_a)

    with _track_shc_sql_queries() as shc_sql_yield:
        own_yield = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers_a,
            json={"crop_name": "Paddy", "farmer_profile_id": prof_a, "area_ha": 1.0},
        )
    assert own_yield.status_code == 200
    assert queried_ids[-1] == prof_a
    _assert_shc_sql_for_profile(shc_sql_yield, prof_a)
    yield_body = own_yield.json()
    # Yield response incorporates Farmer A's acidic pH (5.30), never Farmer B's alkaline pH (8.60) or lab
    assert "5.30" in own_yield.text
    assert "SecretLab-FarmerB" not in own_yield.text
    _assert_no_other_ph(own_yield.text)
    assert "Alkaline soil pH" not in own_yield.text
    assert any(
        adj["factor"] == "soil_ph" and adj["is_observed"] and "5.30" in adj["reason"]
        for adj in yield_body["adjustment_factors"]
    )

    # 3. Farmer A omitting farmer_profile_id on estimate-yield -> uses Farmer A SHC only
    with _track_shc_sql_queries() as shc_sql_implicit_yield:
        implicit_yield = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers_a,
            json={"crop_name": "Paddy", "area_ha": 1.0},
        )
    assert implicit_yield.status_code == 200
    assert queried_ids[-1] == prof_a
    _assert_shc_sql_for_profile(shc_sql_implicit_yield, prof_a)
    assert "SecretLab-FarmerB" not in implicit_yield.text
    _assert_no_other_ph(implicit_yield.text)

    # 4. Farmer A attempting Farmer B's profile ID -> 403 Forbidden and ZERO SHC lookup on both endpoints
    calls_before_attack = len(queried_ids)
    with _track_shc_sql_queries() as shc_sql_idor:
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
            json={"crop_name": "Paddy", "farmer_profile_id": prof_b, "area_ha": 1.0},
        )
        assert idor_yield.status_code == 403
        assert "SecretLab-FarmerB" not in idor_yield.text
        _assert_no_other_ph(idor_yield.text)
        assert "Alkaline soil pH" not in idor_yield.text
        assert len(queried_ids) == calls_before_attack
        assert shc_sql_idor == []


def test_admin_and_buyer_access_and_cross_farmer_shc_denial(
    crop_auth_actors: Dict[str, object],
    monkeypatch: pytest.MonkeyPatch,
):
    queried_ids = _install_context_spy(monkeypatch)
    client = TestClient(app)
    prof_b = crop_auth_actors["profile_b_id"]
    headers_admin = {"Authorization": f"Bearer {crop_auth_actors['token_admin']}"}
    headers_buyer = {"Authorization": f"Bearer {crop_auth_actors['token_buyer']}"}

    with _track_shc_sql_queries() as shc_sql:
        # 1. Explicit policy: ADMIN cannot read another farmer's private SHC via farmer_profile_id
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
        assert "SecretLab-FarmerB" not in admin_yield.text
        assert queried_ids == []

        # 2. Admin without farmer_profile_id falls back cleanly to public regional mode (no cross-farmer SHC)
        admin_public = client.get(
            "/api/v1/crops/suitability",
            headers=headers_admin,
            params={"crop": "Paddy"},
        )
        assert admin_public.status_code == 200
        assert queried_ids[-1] is None

        # 3. Buyer without farmer_profile_id can access public regional suitability and yield
        buyer_public_suit = client.get(
            "/api/v1/crops/suitability",
            headers=headers_buyer,
            params={
                "state": "Kerala",
                "district": "Palakkad",
                "taluk": "Alathur",
                "use_regional_soil_estimate": "true",
                "crop": "Paddy",
            },
        )
        assert buyer_public_suit.status_code == 200
        assert queried_ids[-1] is None
        assert "SecretLab-FarmerA" not in buyer_public_suit.text
        assert "SecretLab-FarmerB" not in buyer_public_suit.text

        buyer_public_yield = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers_buyer,
            json={
                "crop_name": "Paddy",
                "state": "Kerala",
                "district": "Palakkad",
                "soil_ph": 6.2,
                "area_ha": 1.0,
            },
        )
        assert buyer_public_yield.status_code == 200
        assert queried_ids[-1] is None
        assert "SecretLab-FarmerB" not in buyer_public_yield.text
        _assert_no_other_ph(buyer_public_yield.text)

        # 4. Buyer attempting farmer_profile_id is rejected 403 on BOTH endpoints with zero SHC lookup
        calls_before_buyer_attack = len(queried_ids)
        buyer_suit = client.get(
            "/api/v1/crops/suitability",
            headers=headers_buyer,
            params={"farmer_profile_id": prof_b},
        )
        assert buyer_suit.status_code == 403
        assert "SecretLab-FarmerB" not in buyer_suit.text

        buyer_yield = client.post(
            "/api/v1/crops/estimate-yield",
            headers=headers_buyer,
            json={"crop_name": "Paddy", "farmer_profile_id": prof_b},
        )
        assert buyer_yield.status_code == 403
        assert "SecretLab-FarmerB" not in buyer_yield.text
        assert len(queried_ids) == calls_before_buyer_attack
        assert shc_sql == []
