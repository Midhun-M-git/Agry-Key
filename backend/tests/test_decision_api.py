"""API security, authorization, ownership, and end-to-end integration tests for Decision & Onboarding APIs."""

from datetime import date
import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.core.security import create_access_token, get_password_hash
from app.intelligence.decision.units import area_to_hectares
from app.main import app
from app.models.farm import AgriculturalPlot
from app.models.soil import FarmerSoilHealthCard
from app.models.user import FarmerProfile, User, UserRole
from app.services.decision_orchestration_service import decision_orchestration_service

client = TestClient(app)


def _db_session():
    dep = app.dependency_overrides.get(get_db, get_db)
    gen = dep()
    db = next(gen)
    return db, gen


def _close_db_gen(gen):
    try:
        next(gen)
    except StopIteration:
        pass


def _register_and_token(
    *,
    phone_number: str,
    role: UserRole = UserRole.FARMER,
    full_name: str = "Test Farmer",
    password: str = "SecretPass@123",
) -> tuple[int, str]:
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "phone_number": phone_number,
            "password": password,
            "full_name": full_name,
            "role": role.value,
            "preferred_language": "ml",
        },
    )
    assert reg.status_code == 201, reg.text
    login = client.post(
        "/api/v1/auth/login",
        json={"phone_number": phone_number, "password": password},
    )
    assert login.status_code == 200, login.text
    return reg.json()["id"], login.json()["access_token"]


def _valid_decision_payload(**overrides) -> dict:
    payload = {
        "state": "Kerala",
        "district": "Palakkad",
        "season": "VIRIPPU",
        "planting_month": 5,
        "farm_area": 2.0,
        "area_unit": "ha",
        "crops": ["paddy", "banana"],
        "soil_info": {
            "soil_type": "ALLUVIAL",
            "soil_ph": 6.0,
            "drainage": "MODERATE",
        },
        "climate": {
            "seasonal_climate_normal": {
                "temperature_c": 27.5,
                "rainfall_mm": 1600.0,
                "humidity_pct": 80.0,
                "source": "IMD Palakkad Seasonal Normal",
            }
        },
        "water": {
            "irrigation_available": True,
            "water_source": "Canal",
            "effective_rainfall_mm": 400.0,
        },
        "farmer_costs_by_crop": {
            "paddy": [{"category": "land_preparation", "amount": 45000.0, "unit": "INR/ha"}],
            "banana": [{"category": "land_preparation", "amount": 180000.0, "unit": "INR/ha"}],
        },
        "farmer_prices_by_crop": {
            "paddy": {"price": 2400.0, "unit": "quintal"},
            "banana": {"price": 3200.0, "unit": "quintal"},
        },
        "preferences": {
            "risk_preference": "BALANCED",
            "run_sensitivity": False,
        },
        "observation_date": "2026-05-01",
    }
    payload.update(overrides)
    return payload


def test_unauthenticated_requests_rejected_401():
    res_get = client.get("/api/v1/onboarding/farm")
    assert res_get.status_code == 401

    res_post = client.post("/api/v1/decision/plan", json=_valid_decision_payload())
    assert res_post.status_code == 401

    bad_headers = {"Authorization": "Bearer not-a-real-jwt-token"}
    assert client.get("/api/v1/onboarding/farm", headers=bad_headers).status_code == 401
    assert (
        client.post(
            "/api/v1/decision/plan",
            json=_valid_decision_payload(),
            headers=bad_headers,
        ).status_code
        == 401
    )


def test_non_farmer_buyer_role_forbidden_403():
    _, buyer_token = _register_and_token(
        phone_number="+919876543001",
        role=UserRole.BUYER,
        full_name="Buyer User",
    )
    headers = {"Authorization": f"Bearer {buyer_token}"}

    res_get = client.get("/api/v1/onboarding/farm", headers=headers)
    assert res_get.status_code == 403

    res_post = client.post(
        "/api/v1/decision/plan",
        json=_valid_decision_payload(),
        headers=headers,
    )
    assert res_post.status_code == 403


def test_farmer_without_saved_profile_returns_404():
    user_id, token = _register_and_token(
        phone_number="+919876543002",
        role=UserRole.FARMER,
        full_name="No Profile Farmer",
    )
    # Remove auto-initialized profile row so user has zero FarmerProfile records in DB
    db, gen = _db_session()
    try:
        db.query(FarmerProfile).filter(FarmerProfile.user_id == user_id).delete()
        db.commit()
    finally:
        _close_db_gen(gen)

    headers = {"Authorization": f"Bearer {token}"}
    assert client.get("/api/v1/onboarding/farm", headers=headers).status_code == 404
    assert (
        client.post(
            "/api/v1/decision/plan",
            json=_valid_decision_payload(),
            headers=headers,
        ).status_code
        == 404
    )


def test_onboarding_post_and_get_saved_farm_profile_with_shc():
    _, token = _register_and_token(
        phone_number="+919876543003",
        role=UserRole.FARMER,
        full_name="Palakkad Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    onboarding_resp = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "latitude": 10.7867,
            "longitude": 76.6548,
            "plots": [
                {
                    "plot_name": "North Paddy Field",
                    "acreage": 3.0,
                    "soil_type": "ALLUVIAL",
                    "water_source": "Canal",
                },
                {
                    "plot_name": "South Paddy Field",
                    "acreage": 2.0,
                    "soil_type": "ALLUVIAL",
                    "water_source": "Canal",
                },
            ],
            "livestock": [{"animal_type": "Cow", "breed": "Vechur", "head_count": 2}],
            "poultry": [],
            "aquaculture": [],
        },
    )
    assert onboarding_resp.status_code == 200, onboarding_resp.text
    profile_id = onboarding_resp.json()["farmer_profile_id"]

    db, gen = _db_session()
    try:
        shc = FarmerSoilHealthCard(
            farmer_profile_id=profile_id,
            shc_number="KL-PKD-2026-001",
            ph_level=6.1,
            organic_carbon_percent=1.25,
            nitrogen_status="Medium",
            phosphorus_status="High",
            potassium_status="Medium",
            testing_lab_name="Regional Soil Lab Palakkad",
            issue_date=date(2026, 4, 15),
        )
        db.add(shc)
        db.commit()
    finally:
        _close_db_gen(gen)

    get_resp = client.get("/api/v1/onboarding/farm", headers=headers)
    assert get_resp.status_code == 200, get_resp.text
    data = get_resp.json()

    assert data["farmer_profile_id"] == profile_id
    assert data["state"] == "Kerala"
    assert data["district"] == "Palakkad"
    assert len(data["plots"]) == 2
    assert data["total_acreage"] == pytest.approx(5.0)
    assert data["total_area_ha"] == pytest.approx(area_to_hectares(5.0, "acres"), rel=1e-5)
    assert data["default_soil_type"] == "ALLUVIAL"
    assert data["default_water_source"] == "Canal"
    assert data["irrigation_available_inferred"] is True
    assert data["latest_soil_health_card"] is not None
    assert data["latest_soil_health_card"]["ph_level"] == pytest.approx(6.1)
    assert data["latest_soil_health_card"]["organic_carbon_percent"] == pytest.approx(1.25)
    assert data["unit_counts"]["plots"] == 2
    assert data["unit_counts"]["livestock_units"] == 1


def test_cross_user_isolation_and_client_profile_id_rejection():
    _, token_a = _register_and_token(
        phone_number="+919876543004",
        role=UserRole.FARMER,
        full_name="Farmer A",
    )
    user_b_id, token_b = _register_and_token(
        phone_number="+919876543005",
        role=UserRole.FARMER,
        full_name="Farmer B",
    )
    headers_a = {"Authorization": f"Bearer {token_a}"}
    headers_b = {"Authorization": f"Bearer {token_b}"}

    # Farmer A saves Kerala / Palakkad plots
    resp_a = client.post(
        "/api/v1/onboarding/farm",
        headers=headers_a,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [
                {
                    "plot_name": "A-Plot",
                    "acreage": 4.0,
                    "soil_type": "ALLUVIAL",
                    "water_source": "Canal",
                }
            ],
        },
    )
    assert resp_a.status_code == 200
    profile_a_id = resp_a.json()["farmer_profile_id"]

    # Farmer B has no profile -> even passing farmer_profile_id=profile_a_id cannot leak A
    db, gen = _db_session()
    try:
        db.query(FarmerProfile).filter(FarmerProfile.user_id == user_b_id).delete()
        db.commit()
    finally:
        _close_db_gen(gen)

    assert (
        client.get(
            f"/api/v1/onboarding/farm?farmer_profile_id={profile_a_id}",
            headers=headers_b,
        ).status_code
        == 404
    )

    spoofed_payload = _valid_decision_payload(farmer_profile_id=profile_a_id)
    assert (
        client.post(
            "/api/v1/decision/plan",
            json=spoofed_payload,
            headers=headers_b,
        ).status_code
        == 404
    )

    # Now give Farmer B their own distinct profile and confirm:
    # 1) GET query param cannot read A's profile (returns B's own profile)
    # 2) POST body farmer_profile_id is rejected with 422 (extra="forbid")
    resp_b = client.post(
        "/api/v1/onboarding/farm",
        headers=headers_b,
        json={
            "state": "Tamil Nadu",
            "district": "Coimbatore",
            "plots": [
                {
                    "plot_name": "B-Plot",
                    "acreage": 1.5,
                    "soil_type": "RED_LOAM",
                    "water_source": "Borewell",
                }
            ],
        },
    )
    assert resp_b.status_code == 200
    profile_b_id = resp_b.json()["farmer_profile_id"]
    assert profile_b_id != profile_a_id

    get_b = client.get(
        f"/api/v1/onboarding/farm?farmer_profile_id={profile_a_id}",
        headers=headers_b,
    )
    assert get_b.status_code == 200
    assert get_b.json()["farmer_profile_id"] == profile_b_id
    assert get_b.json()["district"] == "Coimbatore"

    assert (
        client.post(
            "/api/v1/decision/plan",
            json=spoofed_payload,
            headers=headers_b,
        ).status_code
        == 422
    )


def test_decision_plan_valid_request_returns_200_with_ranking_and_allocation():
    _, token = _register_and_token(
        phone_number="+919876543006",
        role=UserRole.FARMER,
        full_name="Planning Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    onboard = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [
                {
                    "plot_name": "Main Wetland",
                    "acreage": 5.0,
                    "soil_type": "ALLUVIAL",
                    "water_source": "Canal",
                }
            ],
        },
    )
    assert onboard.status_code == 200
    profile_id = onboard.json()["farmer_profile_id"]

    res = client.post(
        "/api/v1/decision/plan",
        headers=headers,
        json=_valid_decision_payload(farm_area=5.0, area_unit="acres"),
    )
    assert res.status_code == 200, res.text
    body = res.json()

    expected_ha = area_to_hectares(5.0, "acres")
    assert body["plan_status"] in ("OPTIMAL", "FEASIBLE")
    assert body["farm_context"]["authorized_farmer_profile_id"] == profile_id
    assert body["farm_context"]["farm_area_ha"] == pytest.approx(expected_ha, rel=1e-4)
    assert len(body["ranking"]["primary_ranked_crops"]) > 0
    assert len(body["allocation"]["crop_allocations"]) > 0
    assert body["allocation"]["allocated_area_ha"] <= expected_ha + 1e-4


def test_persisted_farm_profile_precedence_and_bound_revalidation():
    _, token = _register_and_token(
        phone_number="+919876543007",
        role=UserRole.FARMER,
        full_name="Authority Check Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    onboard = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [
                {
                    "plot_name": "Small Owned Plot",
                    "acreage": 2.0,
                    "soil_type": "ALLUVIAL",
                    "water_source": "Canal",
                }
            ],
        },
    )
    assert onboard.status_code == 200
    profile_id = onboard.json()["farmer_profile_id"]

    db, gen = _db_session()
    try:
        profile = db.query(FarmerProfile).filter(FarmerProfile.id == profile_id).first()
        profile.sub_district = "Alathur"
        db.add(
            FarmerSoilHealthCard(
                farmer_profile_id=profile_id,
                shc_number="KL-PKD-2026-002",
                ph_level=6.1,
                organic_carbon_percent=1.1,
                nitrogen_status="Medium",
                phosphorus_status="Medium",
                potassium_status="Medium",
                testing_lab_name="Regional Soil Lab Palakkad",
                issue_date=date(2026, 4, 1),
            )
        )
        db.commit()
    finally:
        _close_db_gen(gen)

    # Caller sends conflicting state, district, farm_area, soil_type, soil_ph, water_source
    conflicting_payload = _valid_decision_payload(
        state="Tamil Nadu",
        district="Madurai",
        taluk="WrongTaluk",
        farm_area=15.0,
        area_unit="ha",
        soil_info={
            "soil_type": "SANDY",
            "soil_ph": 8.9,
            "organic_carbon_pct": 0.1,
            "drainage": "WELL_DRAINED",
        },
        water={
            "water_source": "Rainfed",
            "irrigation_available": False,
            "effective_rainfall_mm": 400.0,
        },
    )
    resp = client.post("/api/v1/decision/plan", headers=headers, json=conflicting_payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()

    expected_ha = area_to_hectares(2.0, "acres")
    assert body["farm_context"]["state"] == "Kerala"
    assert body["farm_context"]["district"] == "Palakkad"
    assert body["farm_context"]["taluk"] == "Alathur"
    assert body["farm_context"]["farm_area_ha"] == pytest.approx(expected_ha, rel=1e-4)
    warnings_text = " ".join(body["warnings"])
    assert "Persisted farmer profile state 'Kerala'" in warnings_text
    assert "Persisted farm plot area" in warnings_text
    assert "Persisted Soil Health Card soil_ph" in warnings_text

    # Re-validation check: 5 ha forced minimum exceeds persisted 2.0 acres (~0.809 ha) -> HTTP 422
    invalid_bound_payload = _valid_decision_payload(
        farm_area=10.0,
        area_unit="ha",
        crop_bounds={"paddy": {"min_area": 5.0, "area_unit": "ha", "must_plant": True}},
    )
    resp_invalid = client.post("/api/v1/decision/plan", headers=headers, json=invalid_bound_payload)
    assert resp_invalid.status_code == 422


def test_missing_db_attributes_remain_missing_without_fabrication():
    _, token = _register_and_token(
        phone_number="+919876543008",
        role=UserRole.FARMER,
        full_name="Sparse Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    # Profile exists (Kerala/Palakkad) but zero saved plots and zero SHCs
    client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={"state": "Kerala", "district": "Palakkad", "plots": []},
    )

    sparse_payload = _valid_decision_payload(soil_info=None, climate=None)
    resp = client.post("/api/v1/decision/plan", headers=headers, json=sparse_payload)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["plan_status"] == "INSUFFICIENT_DATA"
    assert "seasonal_climate_normal_or_crop_cycle_forecast" in body["missing_inputs"]


def test_malformed_request_returns_422():
    _, token = _register_and_token(
        phone_number="+919876543009",
        role=UserRole.FARMER,
        full_name="Validation Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    bad_payloads = [
        _valid_decision_payload(crops=[]),
        _valid_decision_payload(crops=["martian_crop"]),
        _valid_decision_payload(farm_area=-5.0),
        _valid_decision_payload(extra_unknown_key="forbidden"),
    ]
    for payload in bad_payloads:
        res = client.post("/api/v1/decision/plan", headers=headers, json=payload)
        assert res.status_code == 422


def test_infeasible_plan_returns_http_200_with_infeasible_status():
    _, token = _register_and_token(
        phone_number="+919876543010",
        role=UserRole.FARMER,
        full_name="Infeasible Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [
                {
                    "plot_name": "Plot 1",
                    "acreage": 2.5,
                    "soil_type": "ALLUVIAL",
                    "water_source": "Canal",
                }
            ],
        },
    )

    payload = _valid_decision_payload(
        crops=["paddy"],
        crop_bounds={"paddy": {"min_area": 0.9, "area_unit": "ha", "must_plant": True}},
        budget={
            "enforced": True,
            "available_budget": 10000.0,
            "budget_unit": "INR",
        },
        preferences={
            "risk_preference": "BALANCED",
            "include_conditional_crops": True,
            "run_sensitivity": False,
        },
    )
    res = client.post("/api/v1/decision/plan", headers=headers, json=payload)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["plan_status"] == "INFEASIBLE"
    assert body["allocation"]["solver_status"] == "INFEASIBLE"
    assert body["allocation"]["crop_allocations"] == []


def test_unexpected_internal_exception_returns_generic_500_without_leaking_secrets(monkeypatch):
    _, token = _register_and_token(
        phone_number="+919876543011",
        role=UserRole.FARMER,
        full_name="Crash Test Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    def _boom(*args, **kwargs):
        raise RuntimeError("postgresql://admin:SUPER_SECRET_PASSWORD_XYZ@localhost/prod")

    monkeypatch.setattr(decision_orchestration_service, "plan_farm_decisions", _boom)

    res = client.post(
        "/api/v1/decision/plan",
        headers=headers,
        json=_valid_decision_payload(),
    )
    assert res.status_code == 500
    assert res.json()["detail"] == "An unexpected internal error occurred while generating the decision plan."
    assert "SUPER_SECRET_PASSWORD_XYZ" not in res.text
    assert "RuntimeError" not in res.text


def test_admin_role_with_owned_profile_allowed_and_missing_profile_404():
    db, gen = _db_session()
    try:
        admin_user = User(
            phone_number="+919876543012",
            hashed_password=get_password_hash("AdminPass@123"),
            full_name="Admin Agronomist",
            role=UserRole.ADMIN,
            preferred_language="en",
            is_active=True,
        )
        db.add(admin_user)
        db.commit()
        db.refresh(admin_user)
        admin_id = admin_user.id
    finally:
        _close_db_gen(gen)

    admin_token = create_access_token(subject=admin_id)
    headers = {"Authorization": f"Bearer {admin_token}"}

    # Admin without FarmerProfile -> 404
    assert client.get("/api/v1/onboarding/farm", headers=headers).status_code == 404

    # Give Admin an owned FarmerProfile + Plot -> 200 on both GET /farm and POST /decision/plan
    db, gen = _db_session()
    try:
        prof = FarmerProfile(
            user_id=admin_id,
            state="Kerala",
            district="Palakkad",
            voice_preference=True,
        )
        db.add(prof)
        db.flush()
        db.add(
            AgriculturalPlot(
                farmer_profile_id=prof.id,
                plot_name="Research Plot",
                acreage=3.0,
                soil_type="ALLUVIAL",
                water_source="Canal",
            )
        )
        db.commit()
    finally:
        _close_db_gen(gen)

    assert client.get("/api/v1/onboarding/farm", headers=headers).status_code == 200
    res_plan = client.post(
        "/api/v1/decision/plan",
        headers=headers,
        json=_valid_decision_payload(),
    )
    assert res_plan.status_code == 200, res_plan.text
