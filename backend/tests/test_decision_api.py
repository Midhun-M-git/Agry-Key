"""API security, authorization, ownership, and end-to-end integration tests for Decision & Onboarding APIs."""

import asyncio
from datetime import date, datetime, timezone
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.database import get_db
from app.core.security import create_access_token, get_password_hash
from app.intelligence.constants import DataQuality
from app.intelligence.decision.models import MissingDataStatus
from app.intelligence.decision.units import area_to_hectares
from app.main import app
from app.models.activity import CropRecord
from app.models.farm import AgriculturalPlot
from app.models.soil import FarmerSoilHealthCard
from app.models.user import FarmerProfile, User, UserRole
from app.routers import decision as decision_router
from app.schemas.decision import AutoDecisionRequest
from app.schemas.onboarding import PlotInputSchema
from app.services.agricultural_data_service import agricultural_data_service
from app.services.decision_orchestration_service import (
    decision_orchestration_service,
    infer_irrigation_from_water_source,
    summarize_saved_plots,
)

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
    with patch("app.routers.auth.generate_otp_code", return_value="471251"):
        assert client.post("/api/v1/auth/request-otp", json={"phone_number": phone_number}).status_code == 200
    reg = client.post(
        "/api/v1/auth/register",
        json={
            "phone_number": phone_number,
            "password": password,
            "otp": "471251",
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


def test_auto_recommend_request_forwards_not_applicable_farmer_cost_to_plan(monkeypatch):
    profile = SimpleNamespace(
        id=7,
        plots=[],
        state="Kerala",
        district="Thrissur",
        sub_district=None,
        village=None,
        latitude=10.60,
        longitude=76.48,
    )
    request = AutoDecisionRequest(
        state="Kerala",
        district="Palakkad",
        season="PUNCHA",
        farm_area=1.0,
        area_unit="acres",
        farmer_costs_by_crop={
            "paddy": [{"category": "packaging", "not_applicable": True}],
        },
    )
    location_context = {
        "state": "Kerala",
        "district": "Palakkad",
        "latitude": 10.60,
        "longitude": 76.48,
        "geo_resolution_status": "RESOLVED",
        "nearest_reference_district_km": None,
    }
    loc_ctx = {
        "location": location_context,
        "geo_resolution": {"candidates": []},
        "soil": {"status": "UNAVAILABLE"},
        "weather": {
            "status": "AVAILABLE",
            "data_quality": "HISTORICAL",
            "geographic_resolution": "DISTRICT",
            "last_updated_at": None,
        },
        "market": {
            "status": "AVAILABLE",
            "data_quality": "HISTORICAL",
            "geographic_resolution": "DISTRICT",
            "last_updated_at": None,
            "observation_days": 0,
            "mandis": [],
            "current_agmarknet": [],
        },
        "fuel": {"official": False},
        "production_records_available": {},
        "cultivation_cost_records_available": {},
        "stale_warnings": [],
    }
    telemetry = {
        "soilgrids": {
            "ph_level": 6.2,
            "organic_carbon_percent": 0.8,
            "soil_texture": "ALLUVIAL",
        },
        "open_meteo": {"temperature_c": 27.0},
        "fuel": None,
        "season": "VIRIPPU",
        "eligible": {"paddy"},
        "missing": [],
        "excluded": {},
    }
    captured = {}

    async def fake_collect_telemetry(*args, **kwargs):
        assert kwargs["season"] == "PUNCHA"
        assert args[3] == "Palakkad"
        return telemetry

    def fake_plan_farm_decisions(plan_request, **kwargs):
        assert plan_request.season == "PUNCHA"
        assert plan_request.district == "Palakkad"
        captured["costs"] = plan_request.farmer_costs_by_crop
        captured["allow_validated_forecast"] = plan_request.preferences.allow_validated_forecast
        return SimpleNamespace(ranking=SimpleNamespace(
            primary_ranked_crops=[], conditional_ranked_crops=[], excluded_crops=[]
        ))

    monkeypatch.setattr(decision_router, "resolve_location_agricultural_context", lambda *args, **kwargs: loc_ctx)
    monkeypatch.setattr(decision_router, "collect_telemetry", fake_collect_telemetry)
    monkeypatch.setattr(decision_router, "district_yield_history", lambda *args, **kwargs: {})
    monkeypatch.setattr(decision_router, "district_intensity", lambda *args, **kwargs: None)
    monkeypatch.setattr(decision_router, "crop_outlook", lambda *args, **kwargs: {})
    def apply_profile(plan_request, **kwargs):
        assert kwargs["profile"].district == "Palakkad"
        return plan_request, [], {}

    monkeypatch.setattr(decision_router, "apply_authoritative_farm_profile", apply_profile)
    monkeypatch.setattr(decision_orchestration_service, "plan_farm_decisions", fake_plan_farm_decisions)
    monkeypatch.setattr(decision_router, "_crop_advice_disclosures", lambda *args, **kwargs: [])

    response = asyncio.run(decision_router.auto_recommend_crops_endpoint(request, profile, object()))

    assert response.geo_resolution_status == "RESOLVED"
    assert captured["costs"]["paddy"][0].amount is None
    assert captured["costs"]["paddy"][0].not_applicable is True
    assert captured["allow_validated_forecast"] is False
    assert response.crop_financial_gate_results[0].status == "NOT_EVALUATED"
    assert response.crop_financial_gate_results[0].blocking_evidence == [
        "financial_evaluation_unavailable"
    ]

    # Legacy telemetry only had one combined missing list. Market/fuel freshness
    # gaps must not become blockers when the newer split fields are absent.
    telemetry["missing"] = ["soil_ph", "agmarknet", "diesel"]
    legacy_response = asyncio.run(
        decision_router.auto_recommend_crops_endpoint(request, profile, object())
    )
    legacy_status = legacy_response.data_collection_status
    assert "soil_ph" in legacy_status["blocking_missing_evidence"]
    assert "agmarknet" not in legacy_status["blocking_missing_evidence"]
    assert {"agmarknet", "diesel"}.issubset(legacy_status["non_blocking_evidence"])
    assert legacy_response.seasonal_crop_ideas[0].suitability_status == "CONDITIONAL"
    legacy_gate = legacy_response.crop_financial_gate_results[0]
    assert legacy_gate.status == "NOT_EVALUATED"
    assert "soil_ph" in legacy_gate.blocking_evidence
    warning = next(
        item for item in legacy_response.stale_warnings
        if item.startswith("Income prediction withheld.")
    )
    assert "soil ph" in warning
    assert "agmarknet" not in warning.lower()
    assert "diesel" not in warning.lower()

    # A shared weather/soil cache must never acquire another plot's history.
    profile.plots = [SimpleNamespace(
        id=15, farmer_confirmed=True, plot_name="South", crop_sowed=False,
        current_crop=None, latitude=10.60, longitude=76.48, acreage=1.0,
    )]
    observation = {"paddy": {"yield_t_ha": 2.0, "harvests": 3,
                              "latest": "2026-12-01", "source": "FARMER_CONFIRMED"}}

    def own_yield(db, owner, pid, crops):
        assert (owner, pid, crops) == (7, 15, {"paddy"})
        return observation

    monkeypatch.setattr(decision_router, "plot_yield_evidence", own_yield)
    dated = {"Banana": {"inr_per_kg": 41, "markets": 5, "day": "2026-12-28"}}
    monkeypatch.setattr(decision_router, "recent_plot_quotes", lambda *_: dated)
    result = asyncio.run(decision_router.auto_recommend_crops_endpoint(
        request.model_copy(update={"plot_id": 15}), profile, object()))
    assert result.data_collection_status["recent_plot_quotes"] == dated
    assert result.recommendation_status == "CROP_IDEAS_ONLY"
    assert not result.recommended_alternatives
    assert "recent_plot_quotes" not in legacy_status
    private = result.data_collection_status["telemetry"]
    assert private["plot_yields"] == observation
    assert private["yield_plot_id"] == 15
    assert "plot_yields" not in telemetry
    assert "plot_yields" not in legacy_status["telemetry"]


def test_financial_gate_blockers_are_auditable_and_reject_nonfinite_money():
    def make_item(**financial_overrides):
        financial = {
            "cost_coverage_status": "COMPLETE_COSTS",
            "cost_items_inr": {"labour": 500.0},
            "price_market": "Fixture market",
            "price_commodity": "Paddy",
            "price_is_stale": False,
            "price_observation_date": "2026-12-01",
            "price_target_date": "2027-03-01",
            "price_source": "Fixture model",
            "total_costs_inr": 1000.0,
            "cultivation_investment_inr": 500.0,
            "financial_status": "complete",
            "forecast_status": "VALIDATED_FORECAST",
            "forecast_model_version": "promoted-model-v1",
            "expected_price_inr_per_tonne": 20000.0,
            "yield_model_status": "ML_VALIDATED",
            "expected_net_return_inr": 500.0,
            "conservative_return_inr": 100.0,
        }
        financial.update(financial_overrides)
        return SimpleNamespace(
            crop_id="paddy",
            crop_name="Paddy",
            financial_summary=SimpleNamespace(**financial),
            risk_assessment=SimpleNamespace(yield_range_t_ha={"expected": 2.0, "mid": 2.0}),
            feasibility_status=SimpleNamespace(value="FEASIBLE"),
            meets_evidence_threshold=True,
            qualification_warnings=[],
            evidence_quality="HIGH",
        )

    assert decision_router._financial_gate_blockers(
        make_item(), agronomically_eligible=True
    ) == []

    for overrides, blocker in [
        ({"price_is_stale": True}, "price_forecast"),
        ({"price_is_stale": None}, "price_forecast"),
        ({"price_market": None}, "price_forecast"),
        ({"cost_items_inr": {"labour": None}}, "cost_coverage"),
        ({"cost_coverage_status": "PARTIAL"}, "cost_coverage"),
    ]:
        assert blocker in decision_router._financial_gate_blockers(
            make_item(**overrides), agronomically_eligible=True
        )

    mid_only_yield = make_item()
    mid_only_yield.risk_assessment.yield_range_t_ha = {"expected": None, "mid": 2.0}
    assert decision_router._financial_gate_blockers(
        mid_only_yield, agronomically_eligible=True
    ) == []

    zero_expected_yield = make_item()
    zero_expected_yield.risk_assessment.yield_range_t_ha = {"expected": 0.0, "mid": 2.0}
    assert "yield_forecast" in decision_router._financial_gate_blockers(
        zero_expected_yield, agronomically_eligible=True
    )

    unversioned_price_forecast = make_item(forecast_model_version=None)
    assert "price_forecast" in decision_router._financial_gate_blockers(
        unversioned_price_forecast, agronomically_eligible=True
    )

    zero_price_forecast = make_item(expected_price_inr_per_tonne=0.0)
    assert "price_forecast" in decision_router._financial_gate_blockers(
        zero_price_forecast, agronomically_eligible=True
    )

    incomplete = make_item(
        cost_coverage_status="PARTIAL",
        total_costs_inr=float("nan"),
        financial_status="incomplete",
        forecast_status="LATEST_OBSERVED",
        forecast_model_version=None,
        yield_model_status="UNAVAILABLE",
        expected_net_return_inr=float("inf"),
        conservative_return_inr=None,
    )
    incomplete.feasibility_status = SimpleNamespace(value="CONDITIONAL")
    incomplete.meets_evidence_threshold = False
    incomplete.evidence_quality = "LOW"
    blockers = set(decision_router._financial_gate_blockers(
        incomplete, agronomically_eligible=False
    ))
    assert blockers == {
        "agronomic_evidence",
        "crop_feasibility",
        "evidence_coverage",
        "cost_coverage",
        "financial_data",
        "price_forecast",
        "yield_forecast",
        "positive_net_return",
        "downside_scenario",
    }

    nonfinite = make_item()
    nonfinite.financial_summary.expected_price_inr_per_tonne = float("nan")
    nonfinite.financial_summary.cultivation_investment_inr = float("nan")
    nonfinite.risk_assessment.yield_range_t_ha["expected"] = float("inf")
    nonfinite_blockers = set(decision_router._financial_gate_blockers(
        nonfinite, agronomically_eligible=True
    ))
    assert {"price_forecast", "yield_forecast", "investment_requirement"}.issubset(
        nonfinite_blockers
    )

    negative_investment = make_item(cultivation_investment_inr=-1.0)
    assert "investment_requirement" in decision_router._financial_gate_blockers(
        negative_investment, agronomically_eligible=True
    )

    idea = decision_router.SeasonalCropIdea(
        crop_id="paddy",
        crop_name="Paddy",
        suitability_status="SEASONAL_CANDIDATE",
    )
    ranking = SimpleNamespace(
        primary_ranked_crops=[make_item()],
        conditional_ranked_crops=[],
        excluded_crops=[],
    )
    passed = decision_router._crop_financial_gate_results(
        seasonal_ideas=[idea],
        ranking=ranking,
        eligible_crop_ids={"paddy"},
        budget_inr=None,
    )
    assert passed[0].status == "FINANCIAL_CHECKS_PASSED"
    assert passed[0].blocking_evidence == []

    budget_blocked = decision_router._crop_financial_gate_results(
        seasonal_ideas=[idea],
        ranking=ranking,
        eligible_crop_ids={"paddy"},
        budget_inr=100.0,
    )
    assert budget_blocked[0].status == "BUDGET_CONSTRAINED"
    assert budget_blocked[0].blocking_evidence == ["budget_match"]

    conditional_ranking = SimpleNamespace(
        primary_ranked_crops=[],
        conditional_ranked_crops=[make_item()],
        excluded_crops=[],
    )
    conditional = decision_router._crop_financial_gate_results(
        seasonal_ideas=[idea],
        ranking=conditional_ranking,
        eligible_crop_ids={"paddy"},
        budget_inr=None,
    )
    assert conditional[0].status == "BLOCKED"
    assert conditional[0].blocking_evidence == ["primary_ranking"]

    conditional_ranking.conditional_ranked_crops[0].feasibility_status = SimpleNamespace(
        value="CONDITIONALLY_FEASIBLE"
    )
    for budget, allowed in [(None, True), (100, False)]:
        gate, = decision_router._crop_financial_gate_results(
            seasonal_ideas=[idea], ranking=conditional_ranking,
            eligible_crop_ids={"paddy"}, budget_inr=budget,
        )
        assert gate.conditional_field_option is allowed
        assert gate.status == "BLOCKED"
        assert "crop_feasibility" in gate.blocking_evidence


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
    assert data["irrigation_available_inferred"] is None
    assert data["farm_area_complete"] is True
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
    summary = body["ranking"]["primary_ranked_crops"][0]["financial_summary"]
    assert summary["price_source_type"] == "FARMER_PROVIDED"
    assert summary["forecast_model_version"] is None
    assert summary["price_lower_inr_per_tonne"] is None
    assert summary["price_upper_inr_per_tonne"] is None
    assert len(body["allocation"]["crop_allocations"]) > 0
    assert body["allocation"]["allocated_area_ha"] <= expected_ha + 1e-4


def test_decision_plan_accepts_and_forwards_amountless_not_applicable_cost(monkeypatch):
    _, token = _register_and_token(
        phone_number="+919876543081",
        role=UserRole.FARMER,
        full_name="Not Applicable Cost Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}
    onboard = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{
                "plot_name": "Main Plot",
                "acreage": 2.0,
                "soil_type": "ALLUVIAL",
                "water_source": "Canal",
            }],
        },
    )
    assert onboard.status_code == 200, onboard.text

    original_plan = decision_orchestration_service.plan_farm_decisions
    observed = {}

    def capture_cost_input(request, **kwargs):
        observed["packaging"] = request.farmer_costs_by_crop["paddy"][1]
        return original_plan(request, **kwargs)

    monkeypatch.setattr(decision_orchestration_service, "plan_farm_decisions", capture_cost_input)
    response = client.post(
        "/api/v1/decision/plan",
        headers=headers,
        json=_valid_decision_payload(
            farmer_costs_by_crop={
                "paddy": [
                    {"category": "land_preparation", "amount": 45000.0, "unit": "INR/ha"},
                    {"category": "packaging", "not_applicable": True},
                ],
                "banana": [
                    {"category": "land_preparation", "amount": 180000.0, "unit": "INR/ha"},
                ],
            }
        ),
    )

    assert response.status_code == 200, response.text
    assert observed["packaging"].amount is None
    assert observed["packaging"].not_applicable is True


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
    # Explicit farmer irrigation_available=False is NOT overwritten by static 'Canal' label
    assert body["input_provenance"]["irrigation_available"]["value"] is False
    assert body["input_provenance"]["irrigation_available"]["data_quality"] == DataQuality.FARMER_PROVIDED.value
    # Authoritative persisted plot & SHC provenance must NOT say 'Caller / API Request' or FARMER_PROVIDED
    assert "AgriculturalPlots" in body["input_provenance"]["total_available_ha"]["source"]
    assert body["input_provenance"]["total_available_ha"]["data_quality"] == DataQuality.HISTORICAL.value
    assert "FarmerSoilHealthCard" in body["input_provenance"]["soil_ph"]["source"]
    assert body["input_provenance"]["soil_ph"]["data_quality"] == DataQuality.HISTORICAL.value
    assert body["input_provenance"]["soil_ph"]["observation_date"] == "2026-04-01"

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


# ---------------------------------------------------------------------------
# M5.3.2 Farm Profile Data Integrity Regression Tests
# ---------------------------------------------------------------------------


def test_water_source_never_fabricates_or_overwrites_irrigation_availability():
    # Keywords including negations never manufacture a boolean assertion
    for raw_label in ("Canal", "Well", "Pond", "River", "Rainfed", "no irrigation", "not irrigated", "non-irrigated"):
        assert infer_irrigation_from_water_source(raw_label) is None
        ctx = agricultural_data_service.resolve_environmental_context(
            state="Kerala",
            district="Palakkad",
            water_source=raw_label,
            irrigation_available=None,
        )
        assert ctx["irrigation_available"] is None
        assert "irrigation_available" not in ctx["provenance"]

    # 1. Saved Canal + explicit request irrigation_available=False -> stays False
    _, token_canal = _register_and_token(
        phone_number="+919876543020",
        role=UserRole.FARMER,
        full_name="Dry Canal Farmer",
    )
    headers_canal = {"Authorization": f"Bearer {token_canal}"}
    client.post(
        "/api/v1/onboarding/farm",
        headers=headers_canal,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [
                {"plot_name": "Canal Plot", "acreage": 2.5, "soil_type": "ALLUVIAL", "water_source": "Canal"}
            ],
        },
    )
    resp_false = client.post(
        "/api/v1/decision/plan",
        headers=headers_canal,
        json=_valid_decision_payload(
            water={"irrigation_available": False, "effective_rainfall_mm": 400.0},
        ),
    )
    assert resp_false.status_code == 200, resp_false.text
    b_false = resp_false.json()
    assert b_false["input_provenance"]["irrigation_available"]["value"] is False
    assert b_false["input_provenance"]["irrigation_available"]["data_quality"] == DataQuality.FARMER_PROVIDED.value
    assert b_false["input_provenance"]["water_source"]["value"] == "Canal"
    assert b_false["input_provenance"]["water_source"]["data_quality"] == DataQuality.HISTORICAL.value
    assert b_false["input_provenance"]["available_water"]["missing_status"] == MissingDataStatus.NOT_PROVIDED.value

    # 2. Saved Canal + missing irrigation_available -> stays NOT_PROVIDED, no assured irrigation claim
    resp_missing = client.post(
        "/api/v1/decision/plan",
        headers=headers_canal,
        json=_valid_decision_payload(
            water={"effective_rainfall_mm": 400.0},
        ),
    )
    assert resp_missing.status_code == 200, resp_missing.text
    b_missing = resp_missing.json()
    assert b_missing["input_provenance"]["irrigation_available"]["value"] is None
    assert b_missing["input_provenance"]["irrigation_available"]["missing_status"] == MissingDataStatus.NOT_PROVIDED.value
    assert b_missing["input_provenance"]["available_water"]["missing_status"] == MissingDataStatus.NOT_PROVIDED.value
    assert "Assured irrigation available." not in str(b_missing["ranking"])

    # 3. Saved Well + request irrigation_available=True -> remains True
    _, token_well = _register_and_token(
        phone_number="+919876543021",
        role=UserRole.FARMER,
        full_name="Well Farmer",
    )
    headers_well = {"Authorization": f"Bearer {token_well}"}
    client.post(
        "/api/v1/onboarding/farm",
        headers=headers_well,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [
                {"plot_name": "Well Plot", "acreage": 2.5, "soil_type": "ALLUVIAL", "water_source": "Well"}
            ],
        },
    )
    resp_true = client.post(
        "/api/v1/decision/plan",
        headers=headers_well,
        json=_valid_decision_payload(
            water={"irrigation_available": True, "effective_rainfall_mm": 400.0},
        ),
    )
    assert resp_true.status_code == 200, resp_true.text
    assert resp_true.json()["input_provenance"]["irrigation_available"]["value"] is True


def test_plot_input_validation_rejects_zero_negative_nan_inf_and_missing():
    for bad in (0.0, -2.5, float("nan"), float("inf"), float("-inf")):
        with pytest.raises(ValidationError):
            PlotInputSchema(plot_name="Bad", acreage=bad, soil_type="ALLUVIAL", water_source="Canal")

    with pytest.raises(ValidationError):
        PlotInputSchema(plot_name="Missing", soil_type="ALLUVIAL", water_source="Canal")

    _, token = _register_and_token(
        phone_number="+919876543022",
        role=UserRole.FARMER,
        full_name="Validation Plot Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}
    for bad_val in (0, -1.0, None):
        plot_item = {"plot_name": "P", "soil_type": "ALLUVIAL", "water_source": "Canal"}
        if bad_val is not None:
            plot_item["acreage"] = bad_val
        r = client.post(
            "/api/v1/onboarding/farm",
            headers=headers,
            json={"state": "Kerala", "district": "Palakkad", "plots": [plot_item]},
        )
        assert r.status_code == 422


def test_incomplete_or_legacy_invalid_plot_areas_handled_safely_and_never_override():
    # Unit-level checks on legacy invalid DB plot records (None, 0, negative, NaN, inf)
    summary_valid = summarize_saved_plots(
        [
            SimpleNamespace(id=1, plot_name="P1", acreage=2.25, soil_type="ALLUVIAL", water_source="Canal"),
            SimpleNamespace(id=2, plot_name="P2", acreage=1.75, soil_type="ALLUVIAL", water_source="Canal"),
        ]
    )
    assert summary_valid["farm_area_complete"] is True
    assert summary_valid["area_is_authoritative"] is True
    assert summary_valid["total_acreage"] == pytest.approx(4.0)
    assert summary_valid["total_area_ha"] == pytest.approx(area_to_hectares(4.0, "acres"), rel=1e-5)

    for bad_acreage in (None, 0.0, -3.0, float("nan"), float("inf"), float("-inf")):
        partial = summarize_saved_plots(
            [
                SimpleNamespace(id=1, plot_name="ValidPlot", acreage=3.0, soil_type="ALLUVIAL", water_source="Canal"),
                SimpleNamespace(id=2, plot_name="CorruptPlot", acreage=bad_acreage, soil_type="ALLUVIAL", water_source="Canal"),
            ]
        )
        assert partial["farm_area_complete"] is False
        assert partial["area_is_authoritative"] is False
        assert partial["total_acreage"] is None
        assert partial["total_area_ha"] is None
        assert partial["warnings"]

    # API-level end-to-end check: valid plot (3.0 ac) + legacy 0.0 / negative plot in DB
    _, token = _register_and_token(
        phone_number="+919876543023",
        role=UserRole.FARMER,
        full_name="Partial Plot Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}
    onboard = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{"plot_name": "ValidPlot", "acreage": 3.0, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
        },
    )
    profile_id = onboard.json()["farmer_profile_id"]

    db, gen = _db_session()
    try:
        db.add(
            AgriculturalPlot(
                farmer_profile_id=profile_id,
                plot_name="LegacyZeroPlot",
                acreage=0.0,
                soil_type="ALLUVIAL",
                water_source="Canal",
            )
        )
        db.commit()
    finally:
        _close_db_gen(gen)

    get_resp = client.get("/api/v1/onboarding/farm", headers=headers)
    assert get_resp.status_code == 200, get_resp.text
    get_data = get_resp.json()
    assert get_data["farm_area_complete"] is False
    assert get_data["total_acreage"] is None
    assert get_data["total_area_ha"] is None
    assert get_data["warnings"]

    # POST /decision/plan must preserve request farm_area (2.5 ha) instead of overriding with 3.0 acres
    plan_resp = client.post(
        "/api/v1/decision/plan",
        headers=headers,
        json=_valid_decision_payload(farm_area=2.5, area_unit="ha"),
    )
    assert plan_resp.status_code == 200, plan_resp.text
    plan_body = plan_resp.json()
    assert plan_body["farm_context"]["farm_area_ha"] == pytest.approx(2.5, rel=1e-4)
    assert plan_body["input_provenance"]["total_available_ha"]["source"] == "Caller / API Request"
    assert plan_body["input_provenance"]["total_available_ha"]["data_quality"] == DataQuality.FARMER_PROVIDED.value
    assert any("incomplete" in w.lower() for w in plan_body["warnings"])


def test_reonboarding_does_not_double_count_and_preserves_history():
    _, token = _register_and_token(
        phone_number="+919876543024",
        role=UserRole.FARMER,
        full_name="Reonboard Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    payload_1 = {
        "state": "Kerala",
        "district": "Palakkad",
        "plots": [
            {"plot_name": "North Plot", "acreage": 2.0, "soil_type": "ALLUVIAL", "water_source": "Canal"},
            {"plot_name": "South Plot", "acreage": 3.0, "soil_type": "ALLUVIAL", "water_source": "Canal"},
        ],
    }
    r1 = client.post("/api/v1/onboarding/farm", headers=headers, json=payload_1)
    assert r1.status_code == 200
    profile_id = r1.json()["farmer_profile_id"]

    # Attach SHC to South Plot, and CropRecord to North Plot
    db, gen = _db_session()
    try:
        plots = (
            db.query(AgriculturalPlot)
            .filter(AgriculturalPlot.farmer_profile_id == profile_id)
            .order_by(AgriculturalPlot.id.asc())
            .all()
        )
        north_id, south_id = plots[0].id, plots[1].id
        shc = FarmerSoilHealthCard(
            farmer_profile_id=profile_id,
            plot_id=south_id,
            ph_level=6.3,
            organic_carbon_percent=1.0,
            testing_lab_name="KVK Lab",
            issue_date=datetime(2026, 4, 10, 9, 0, tzinfo=timezone.utc),
        )
        rec = CropRecord(
            plot_id=north_id,
            crop_name="Paddy",
            season="VIRIPPU",
            quantity_produced=20.0,
            quantity_unit="quintal",
        )
        db.add_all([shc, rec])
        db.commit()
        shc_id = shc.id
    finally:
        _close_db_gen(gen)

    # 1. Re-submit identical plots -> still 5.0 acres (NO double counting)
    r2 = client.post("/api/v1/onboarding/farm", headers=headers, json=payload_1)
    assert r2.status_code == 200
    g2 = client.get("/api/v1/onboarding/farm", headers=headers).json()
    assert g2["total_acreage"] == pytest.approx(5.0)
    assert len(g2["plots"]) == 2

    # 2. Removing North Plot (which has CropRecord!) returns 409 and rolls back cleanly without changing portfolio
    r_conflict = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Tamil Nadu",
            "district": "Madurai",
            "plots": [{"plot_name": "South Plot", "acreage": 3.0, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
        },
    )
    assert r_conflict.status_code == 409
    g_after_rollback = client.get("/api/v1/onboarding/farm", headers=headers).json()
    assert g_after_rollback["state"] == "Kerala"
    assert g_after_rollback["total_acreage"] == pytest.approx(5.0)

    # 3. Updating North Plot & removing unreferenced South Plot (has SHC only) preserves SHC with plot_id=None
    r3 = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{"plot_name": "North Plot", "acreage": 4.25, "soil_type": "LATERITE", "water_source": "Well"}],
        },
    )
    assert r3.status_code == 200
    g3 = client.get("/api/v1/onboarding/farm", headers=headers).json()
    assert g3["total_acreage"] == pytest.approx(4.25)
    assert len(g3["plots"]) == 1
    assert g3["plots"][0]["id"] == north_id
    assert g3["plots"][0]["water_source"] == "Well"
    assert g3["latest_soil_health_card"] is not None
    assert g3["latest_soil_health_card"]["id"] == shc_id
    assert g3["latest_soil_health_card"]["plot_id"] is None


def test_shc_non_midnight_datetime_nulls_last_tie_break_and_partial_fields():
    _, token = _register_and_token(
        phone_number="+919876543025",
        role=UserRole.FARMER,
        full_name="SHC Edge Case Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}
    onboard = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{"plot_name": "SHC Plot", "acreage": 2.0, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
        },
    )
    profile_id = onboard.json()["farmer_profile_id"]

    db, gen = _db_session()
    try:
        # Card 1: older date, full values
        c1 = FarmerSoilHealthCard(
            farmer_profile_id=profile_id,
            ph_level=5.2,
            organic_carbon_percent=0.5,
            testing_lab_name="Older Lab",
            issue_date=datetime(2026, 3, 1, 8, 15, tzinfo=timezone.utc),
        )
        # Card 2: same latest non-midnight timestamp (earlier id)
        c2 = FarmerSoilHealthCard(
            farmer_profile_id=profile_id,
            ph_level=5.9,
            organic_carbon_percent=0.95,
            testing_lab_name="Equal Date Older ID Lab",
            issue_date=datetime(2026, 4, 15, 14, 30, tzinfo=timezone.utc),
        )
        # Card 3: same latest non-midnight timestamp, HIGHER id -> missing organic_carbon_percent!
        c3 = FarmerSoilHealthCard(
            farmer_profile_id=profile_id,
            ph_level=6.4,
            organic_carbon_percent=None,
            testing_lab_name="Latest Lab Palakkad",
            issue_date=datetime(2026, 4, 15, 14, 30, tzinfo=timezone.utc),
        )
        # Card 4: undated card (higher id, issue_date=None) -> MUST NOT beat dated cards!
        c4 = FarmerSoilHealthCard(
            farmer_profile_id=profile_id,
            ph_level=8.5,
            organic_carbon_percent=2.5,
            testing_lab_name="Undated Lab",
            issue_date=None,
        )
        db.add_all([c1, c2, c3, c4])
        db.commit()
        expected_shc_id = c3.id

        ctx = agricultural_data_service.resolve_environmental_context(
            state="Kerala",
            district="Palakkad",
            farmer_profile_id=profile_id,
            db=db,
        )
        assert ctx["soil_ph"] == pytest.approx(6.4)
    finally:
        _close_db_gen(gen)

    # 1. GET /onboarding/farm handles non-midnight datetime without error and returns c3
    g = client.get("/api/v1/onboarding/farm", headers=headers)
    assert g.status_code == 200, g.text
    shc_json = g.json()["latest_soil_health_card"]
    assert shc_json["id"] == expected_shc_id
    assert shc_json["ph_level"] == pytest.approx(6.4)

    # 2. POST /decision/plan: persisted pH (6.4) overrides request pH (7.9),
    # while missing organic_carbon_percent on SHC preserves request organic_carbon_pct (1.35) & caller provenance!
    plan = client.post(
        "/api/v1/decision/plan",
        headers=headers,
        json=_valid_decision_payload(
            soil_info={
                "soil_type": "ALLUVIAL",
                "soil_ph": 7.9,
                "organic_carbon_pct": 1.35,
                "drainage": "MODERATE",
                "source": "Caller Soil Report",
                "observation_date": "2026-03-20",
            }
        ),
    )
    assert plan.status_code == 200, plan.text
    body = plan.json()
    ph_prov = body["input_provenance"]["soil_ph"]
    oc_prov = body["input_provenance"]["organic_carbon_pct"]

    assert ph_prov["value"] == pytest.approx(6.4)
    assert f"FarmerSoilHealthCard #{expected_shc_id}" in ph_prov["source"]
    assert ph_prov["observation_date"] == "2026-04-15"
    assert ph_prov["data_quality"] == DataQuality.HISTORICAL.value

    assert oc_prov["value"] == pytest.approx(1.35)
    assert oc_prov["source"] == "Caller Soil Report"
    assert oc_prov["observation_date"] == "2026-03-20"
    assert oc_prov["data_quality"] == DataQuality.FARMER_PROVIDED.value


def test_onboarding_post_authorization_aligned_with_farmer_and_admin_roles():
    # Unauthenticated -> 401
    onboard_body = {
        "state": "Kerala",
        "district": "Palakkad",
        "plots": [{"plot_name": "Plot 1", "acreage": 1.5, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
    }
    assert client.post("/api/v1/onboarding/farm", json=onboard_body).status_code == 401

    # BUYER -> 403
    _, buyer_token = _register_and_token(
        phone_number="+919876543026",
        role=UserRole.BUYER,
        full_name="Buyer Rejected",
    )
    assert (
        client.post(
            "/api/v1/onboarding/farm",
            headers={"Authorization": f"Bearer {buyer_token}"},
            json=onboard_body,
        ).status_code
        == 403
    )

    # ADMIN -> allowed ONLY for own profile
    db, gen = _db_session()
    try:
        admin_user = User(
            phone_number="+919876543027",
            hashed_password=get_password_hash("AdminPass@123"),
            full_name="Admin Own Profile",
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
    r_admin = client.post(
        "/api/v1/onboarding/farm",
        headers={"Authorization": f"Bearer {admin_token}"},
        json=onboard_body,
    )
    assert r_admin.status_code == 200, r_admin.text
    g_admin = client.get("/api/v1/onboarding/farm", headers={"Authorization": f"Bearer {admin_token}"})
    assert g_admin.status_code == 200
    assert g_admin.json()["farmer_profile_id"] == r_admin.json()["farmer_profile_id"]


def test_non_plot_units_survive_plot_only_reonboarding_no_duplicates_explicit_delete_and_rollback():
    from app.models.activity import LivestockRecord

    _, token = _register_and_token(
        phone_number="+919876543030",
        role=UserRole.FARMER,
        full_name="Multi-Sector Farmer",
    )
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Initial onboarding with plot + livestock + poultry + aquaculture
    r1 = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{"plot_name": "Plot A", "acreage": 2.0, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
            "livestock": [{"animal_type": "Cow", "breed": "Vechur", "head_count": 3}],
            "poultry": [{"bird_type": "Hen", "bird_count": 20}],
            "aquaculture": [{"pond_name": "Pond 1", "pond_size_acres": 0.5, "fish_species": "Karimeen"}],
        },
    )
    assert r1.status_code == 200, r1.text

    g1 = client.get("/api/v1/onboarding/farm", headers=headers).json()
    assert len(g1["livestock"]) == 1
    assert g1["livestock"][0]["animal_type"] == "Cow"
    assert len(g1["poultry"]) == 1
    assert g1["poultry"][0]["bird_count"] == 20
    assert len(g1["aquaculture"]) == 1
    assert g1["aquaculture"][0]["fish_species"] == "Karimeen"
    livestock_id = g1["livestock"][0]["id"]

    # 2. Plot-only re-onboarding (omitting livestock/poultry/aquaculture) -> all non-plot units survive!
    r2 = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{"plot_name": "Plot A", "acreage": 3.0, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
        },
    )
    assert r2.status_code == 200, r2.text
    g2 = client.get("/api/v1/onboarding/farm", headers=headers).json()
    assert g2["total_acreage"] == pytest.approx(3.0)
    assert len(g2["livestock"]) == 1 and g2["livestock"][0]["id"] == livestock_id
    assert len(g2["poultry"]) == 1
    assert len(g2["aquaculture"]) == 1

    # 3. Re-submitting same units does not create duplicate rows
    r3 = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{"plot_name": "Plot A", "acreage": 3.0, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
            "livestock": [{"animal_type": "Cow", "breed": "Vechur", "head_count": 4}],
            "poultry": [{"bird_type": "Hen", "bird_count": 20}],
            "aquaculture": [{"pond_name": "Pond 1", "pond_size_acres": 0.5, "fish_species": "Karimeen"}],
        },
    )
    assert r3.status_code == 200
    g3 = client.get("/api/v1/onboarding/farm", headers=headers).json()
    assert len(g3["livestock"]) == 1 and g3["livestock"][0]["head_count"] == 4
    assert len(g3["poultry"]) == 1
    assert len(g3["aquaculture"]) == 1

    # 4. Explicit empty list deletes unreferenced poultry/aquaculture cleanly
    r4 = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{"plot_name": "Plot A", "acreage": 3.0, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
            "poultry": [],
        },
    )
    assert r4.status_code == 200
    g4 = client.get("/api/v1/onboarding/farm", headers=headers).json()
    assert len(g4["poultry"]) == 0
    assert len(g4["livestock"]) == 1
    assert len(g4["aquaculture"]) == 1

    # 5. Historical LivestockRecord blocks deleting livestock -> 409 & atomic rollback keeps aquaculture intact!
    db, gen = _db_session()
    try:
        db.add(LivestockRecord(unit_id=livestock_id, product_name="Milk", daily_yield_liters=8.0))
        db.commit()
    finally:
        _close_db_gen(gen)

    r_fail = client.post(
        "/api/v1/onboarding/farm",
        headers=headers,
        json={
            "state": "Kerala",
            "district": "Palakkad",
            "plots": [{"plot_name": "Plot A", "acreage": 9.0, "soil_type": "ALLUVIAL", "water_source": "Canal"}],
            "aquaculture": [],
            "livestock": [],
        },
    )
    assert r_fail.status_code == 409
    g_after = client.get("/api/v1/onboarding/farm", headers=headers).json()
    assert g_after["total_acreage"] == pytest.approx(3.0)
    assert len(g_after["livestock"]) == 1
    assert len(g_after["aquaculture"]) == 1




def test_saved_plot_summary_preserves_planted_empty_and_unknown_states():
    from types import SimpleNamespace

    plots = [
        SimpleNamespace(id=1, plot_name="Paddy", acreage=1, crop_sowed=True, current_crop="paddy"),
        SimpleNamespace(id=2, plot_name="Dry", acreage=1, crop_sowed=False, current_crop=None),
        SimpleNamespace(id=3, plot_name="Unknown", acreage=1),
    ]
    saved = summarize_saved_plots(plots)["plots"]
    assert [item["crop_sowed"] for item in saved] == [True, False, None]
    assert saved[0]["current_crop"] == "paddy"
    assert [item["crops_currently_grown"] for item in saved] == [["paddy"], [], []]
