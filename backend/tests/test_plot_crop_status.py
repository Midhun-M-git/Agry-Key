from fastapi.testclient import TestClient
import pytest
from types import SimpleNamespace

from app.core.database import SessionLocal, get_db
from app.core.security import create_access_token
from app.main import app
from app.models.farm import AgriculturalPlot
from app.models.user import FarmerProfile, User, UserRole


@pytest.fixture()
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.rollback()
        for phone in ("+919876591001", "+919876591002"):
            u = db.query(User).filter(User.phone_number == phone).first()
            if u is not None:
                p = db.query(FarmerProfile).filter(FarmerProfile.user_id == u.id).first()
                if p is not None:
                    db.query(AgriculturalPlot).filter(AgriculturalPlot.farmer_profile_id == p.id).delete(
                        synchronize_session=False
                    )
                    db.delete(p)
                db.delete(u)
        db.commit()
        db.close()


def _create_farmer_with_plot(db, phone: str, *, district: str = "Thrissur", acreage: float = 0.34):
    user = User(phone_number=phone, full_name="Thrissur Farmer", role=UserRole.FARMER, is_active=True)
    db.add(user)
    db.flush()
    profile = FarmerProfile(
        user_id=user.id,
        state="Kerala",
        district=district,
        latitude=10.5276,
        longitude=76.2144,
    )
    db.add(profile)
    db.flush()
    plot = AgriculturalPlot(
        farmer_profile_id=profile.id,
        plot_name="Home Plot",
        acreage=acreage,
        area_ha=round(acreage * 0.40468564224, 6),
        soil_type="LATERITE",
        water_source="Open Well",
        latitude=10.5276,
        longitude=76.2144,
        farmer_confirmed=True,
    )
    db.add(plot)
    db.commit()
    db.refresh(user)
    db.refresh(profile)
    db.refresh(plot)
    return user, profile, plot


def test_patch_plot_crop_status_validation_ownership_and_persistence(db_session):
    owner, _, owner_plot = _create_farmer_with_plot(db_session, "+919876591001")
    other, _, _ = _create_farmer_with_plot(db_session, "+919876591002")

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    try:
        client = TestClient(app)
        owner_tok = create_access_token(subject=str(owner.id))
        other_tok = create_access_token(subject=str(other.id))

        # Initial plot leaves crop_sowed unanswered (None)
        farm_res = client.get("/api/v1/onboarding/farm", headers={"Authorization": f"Bearer {owner_tok}"})
        assert farm_res.status_code == 200
        assert farm_res.json()["plots"][0]["crop_sowed"] is None
        assert farm_res.json()["plots"][0]["current_crop"] is None

        # Setting crop_sowed=True without a crop is rejected (422)
        bad_res = client.patch(
            f"/api/v1/onboarding/plots/{owner_plot.id}/crop-status",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"crop_sowed": True, "current_crop": "  "},
        )
        assert bad_res.status_code == 422

        # Other farmer cannot read or modify owner's plot
        foreign_res = client.patch(
            f"/api/v1/onboarding/plots/{owner_plot.id}/crop-status",
            headers={"Authorization": f"Bearer {other_tok}"},
            json={"crop_sowed": True, "current_crop": "Paddy"},
        )
        assert foreign_res.status_code == 404

        # Setting crop_sowed=True persists canonical crop ID and timestamp
        sowed_res = client.patch(
            f"/api/v1/onboarding/plots/{owner_plot.id}/crop-status",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"crop_sowed": True, "current_crop": "Paddy"},
        )
        assert sowed_res.status_code == 200, sowed_res.text
        sowed_body = sowed_res.json()
        assert sowed_body["crop_sowed"] is True
        assert sowed_body["current_crop"] == "paddy"
        assert sowed_body["crops_currently_grown"] == ["paddy"]
        assert sowed_body["sowed_at"] is not None

        # Switching to crop_sowed=False (Planning) clears current_crop
        plan_res = client.patch(
            f"/api/v1/onboarding/plots/{owner_plot.id}/crop-status",
            headers={"Authorization": f"Bearer {owner_tok}"},
            json={"crop_sowed": False},
        )
        assert plan_res.status_code == 200, plan_res.text
        plan_body = plan_res.json()
        assert plan_body["crop_sowed"] is False
        assert plan_body["current_crop"] is None
        assert plan_body["crops_currently_grown"] == []
        assert plan_body["sowed_at"] is None
    finally:
        app.dependency_overrides.pop(get_db)


def test_recent_plot_report_fills_only_soil_gaps_in_crop_advice(db_session, monkeypatch):
    from app.intelligence.processing.evidence import today_ist
    from app.models.soil import FarmerSoilHealthCard
    from app.services import farm_telemetry
    from app.routers import decision

    user, profile, plot = _create_farmer_with_plot(db_session, "+919876591001")
    headers = {"Authorization": f"Bearer {create_access_token(subject=str(user.id))}"}
    client = TestClient(app)

    def recommend():
        response = client.post("/api/v1/decision/auto-recommend", headers=headers, json={"plot_id": plot.id})
        assert response.status_code == 200, response.text
        return response.json()

    soil_keys = {"soil_ph", "clay", "organic_carbon"}
    before = recommend()["data_collection_status"]
    assert soil_keys.issubset(before["agronomic_missing_evidence"])
    try:
        saved = client.post("/api/v1/soil/report", headers=headers, json={
            "farmer_profile_id": profile.id, "plot_id": plot.id, "testing_lab_name": "Fixture Lab",
            "issue_date": today_ist().isoformat(), "ph_level": 6.5,
            "organic_carbon_percent": 1.2, "clay_percent": 28,
        })
        assert saved.status_code == 201, saved.text
        after = recommend()
        evidence = after["data_collection_status"]
        assert set(evidence["agronomic_missing_evidence"]) == set(before["agronomic_missing_evidence"]) - soil_keys
        assert evidence["telemetry"]["screening_soil"]["clay_percent"] == 28
        assert evidence["telemetry"]["screening_soil_sources"]["clay_percent"] == "FARMER_LABORATORY"
        assert not after["recommended_alternatives"]

        # A newer test on another field must not overwrite this plot's report.
        other = AgriculturalPlot(farmer_profile_id=profile.id, plot_name="Other", acreage=1,
                                 soil_type="LATERITE", water_source="Open Well")
        db_session.add(other)
        db_session.commit()
        db_session.add(FarmerSoilHealthCard(
            plot_id=other.id, farmer_profile_id=profile.id, ph_level=4.2,
            issue_date=db_session.get(FarmerSoilHealthCard, saved.json()["id"]).issue_date,
            testing_lab_name="Other lab",
        ))
        db_session.commit()
        build = farm_telemetry.build_energy_coupled_knowledge_base

        def with_weather(**inputs):
            inputs.update(weather={"temperature_c": 27, "topsoil_m3_m3": 0.3, "et0_mm": 3},
                          nasa={"annual_rainfall_mm": 2500})
            return build(**inputs)

        monkeypatch.setattr(farm_telemetry, "build_energy_coupled_knowledge_base", with_weather)
        planned = []
        original_plan = decision.decision_orchestration_service.plan_farm_decisions

        def capture_plan(request, **kwargs):
            planned.append(request.soil_info.soil_ph)
            return original_plan(request, **kwargs)

        monkeypatch.setattr(decision.decision_orchestration_service, "plan_farm_decisions", capture_plan)
        screened = recommend()
        assert screened["data_collection_status"]["agronomic_missing_evidence"] == []
        assert planned == [6.5]
        assert not screened["recommended_alternatives"]
    finally:
        db_session.rollback()
        db_session.query(FarmerSoilHealthCard).filter_by(farmer_profile_id=profile.id).delete()
        db_session.commit()


def test_selected_plot_does_not_bypass_missing_evidence(db_session, monkeypatch):
    user, _, plot = _create_farmer_with_plot(db_session, "+919876591001")
    plot.crop_sowed = True
    plot.current_crop = "paddy"
    db_session.commit()

    async def missing_weather(*args, **kwargs):
        return {"missing": ["weather"], "eligible": [], "fuel": None}

    monkeypatch.setattr("app.routers.decision.collect_telemetry", missing_weather)
    response = TestClient(app).post(
        "/api/v1/decision/auto-recommend",
        headers={"Authorization": f"Bearer {create_access_token(subject=str(user.id))}"},
        json={"plot_id": plot.id},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["active_plot_id"] == plot.id
    assert body["active_plot_name"] == plot.plot_name
    assert body["active_plot_crop_sowed"] is True
    assert body["active_plot_current_crop"] == "paddy"
    assert "weather" in body["data_collection_status"]["missing_evidence"]
    assert body["recommended_alternatives"] == []
    assert body["decision_plan"] is None
    assert body["original_crop_net_profit_inr"] is None


def test_auto_recommend_withholds_validated_forecast_without_promoted_model(db_session, monkeypatch):
    """Validated-but-unpromoted price models must not power financial recommendations.

    Auto recommendations only opt into explicitly PROMOTED models. An observed
    market price without a promoted forecast remains advisory, not a forecast.
    """
    import app.routers.decision as decision_module

    user, _, plot = _create_farmer_with_plot(db_session, "+919876591002")

    async def eligible_telemetry(*args, **kwargs):
        return {
            "missing": [],
            "eligible": ["paddy"],
            "fuel": None,
            "excluded": {},
            "season": "VIRIPPU",
            "open_meteo": {"temperature_c": 28.5},
            "soilgrids": {"ph_level": 6.5, "organic_carbon_percent": 1.2, "soil_texture": "loam"},
        }

    monkeypatch.setattr("app.routers.decision.collect_telemetry", eligible_telemetry)

    captured: dict = {}

    def fake_apply_authoritative_farm_profile(plan_req, *, profile, db, soil_already_resolved):
        assert soil_already_resolved
        captured["allow_validated_forecast"] = plan_req.preferences.allow_validated_forecast
        return plan_req, [], {}

    monkeypatch.setattr(
        "app.routers.decision.apply_authoritative_farm_profile",
        fake_apply_authoritative_farm_profile,
    )

    financial_summary = SimpleNamespace(
        cost_coverage_status="COMPLETE_COSTS",
        cost_items_inr={"labour": 18750.0, "transportation": 1250.0},
        financial_status="complete",
        forecast_status="UNAVAILABLE_NO_PROMOTED_MODEL",
        forecast_model_version=None,
        yield_model_status="ML_VALIDATED",
        yield_model_version="paddy-yield-v1",
        included_transport_inr=1250.0,
        expected_net_return_inr=60000.0,
        total_costs_inr=20000.0,
        conservative_return_inr=35000.0,
        optimistic_return_inr=80000.0,
        cultivation_investment_inr=20000.0,
        expected_price_inr_per_tonne=25000.0,
        price_source_type="OBSERVED_MARKET_PRICE",
        price_source="District mandi observations",
        price_observation_date=None,
        price_target_date=None,
        price_is_stale=False,
        price_lower_inr_per_tonne=23000.0,
        price_upper_inr_per_tonne=27000.0,
    )
    ranked_item = SimpleNamespace(
        crop_id="paddy",
        crop_name="Paddy",
        feasibility_status=SimpleNamespace(value="FEASIBLE"),
        meets_evidence_threshold=True,
        evidence_quality="HIGH",
        evidence_coverage_pct=100.0,
        financial_summary=financial_summary,
        risk_assessment=SimpleNamespace(yield_range_t_ha={"expected": 3.2}, disclaimer="not a probability"),
        risks=["Weather risk"],
        rank_explanation="No promoted price model is available for a farmer-facing forecast.",
        qualification_warnings=[],
    )

    def fake_plan_farm_decisions(plan_req, **kwargs):
        captured["planner_allow_validated_forecast"] = plan_req.preferences.allow_validated_forecast
        return SimpleNamespace(
            ranking=SimpleNamespace(
                primary_ranked_crops=[ranked_item],
                conditional_ranked_crops=[],
                excluded_crops=[],
            ),
            warnings=[],
        )

    monkeypatch.setattr(
        decision_module.decision_orchestration_service, "plan_farm_decisions", fake_plan_farm_decisions
    )

    response = TestClient(app).post(
        "/api/v1/decision/auto-recommend",
        headers={"Authorization": f"Bearer {create_access_token(subject=str(user.id))}"},
        json={"plot_id": plot.id},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert captured["allow_validated_forecast"] is False
    assert captured["planner_allow_validated_forecast"] is False
    assert body["recommendation_status"] == "CROP_IDEAS_ONLY"
    assert body["data_collection_status"]["recommendation_status"] == "EVIDENCE_INSUFFICIENT"
    assert body["recommended_alternatives"] == []
    assert body["crop_financial_gate_results"][0]["status"] == "BLOCKED"
    assert body["crop_financial_gate_results"][0]["blocking_evidence"] == ["price_forecast"]
    assert body["data_collection_status"]["financial_missing_evidence"] == ["price_forecast"]
    assert "paddy" in body["data_collection_status"]["telemetry"]["crop_outlook"]


def test_learning_prediction_matches_migration_float():
    from sqlalchemy import Float
    from app.models.learning import LearningObservation

    assert type(LearningObservation.__table__.c.prediction_before.type) is Float

def test_crop_outlook_withholds_peer_counts_and_checks_contiguous_forecasts(db_session):
    from datetime import datetime, timedelta, timezone
    from app.intelligence.processing.evidence import today_ist
    from app.models.climate import WeatherObservation
    from app.services.crop_outlook import crop_outlook

    db = db_session
    district = "Outlook test"
    _, profile, own = _create_farmer_with_plot(db, "+919876591001", district=district)
    _, _, other = _create_farmer_with_plot(db, "+919876591002", district=district)
    now = datetime.now(timezone.utc)
    for plot, crop in [(own, "Paddy"), (other, "Banana")]:
        plot.crop_sowed, plot.current_crop, plot.sowed_at = True, crop, now
    for offset in [0, 1, 3]:
        db.add(WeatherObservation(
            district=district, state="Kerala", latitude=10, longitude=76,
            observation_date=today_ist() + timedelta(days=offset), observation_type="FORECAST_DAILY",
            temp_min_c=21, temp_max_c=40 if offset == 1 else 28,
            fetched_at=now, dedupe_key=f"outlook-{offset}",
        ))
    db.flush()
    result = crop_outlook(db, "Kerala", district, profile.id, ["paddy", "banana"])
    for facts in result.values():
        assert "matching_plot_reports" not in facts and "other_plot_reports" not in facts
    assert result["paddy"]["forecast_days"] == 2
    assert result["paddy"]["temperature_days_in_range"] == 1
    live = crop_outlook(db, "Kerala", district, profile.id, ["paddy"], {today_ist().isoformat(): [20, 30]})
    assert live["paddy"]["forecast_days"] == live["paddy"]["temperature_days_in_range"] == 1
    other.sowed_at = now - timedelta(days=91)
    db.flush()
    assert "other_plot_reports" not in crop_outlook(db, "Kerala", district, profile.id, ["banana"])["banana"]
