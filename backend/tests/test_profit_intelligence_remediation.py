"""Regression tests for Profit Intelligence review remediation.

Covers: cost-completeness contract and recommendation gating (H1), field-level
soil/weather provenance forwarding (M1), per-cohort regional supply privacy
(M2), area validation and error leakage (M3/M4), ROI/freight/season financial
corrections (L1-L3), and low-priority hardening (L4-L10).
"""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import uuid
from typing import Any, Dict

from fastapi.testclient import TestClient
import pytest

from app.core.database import SessionLocal
from app.main import app
from app.models.economics import CultivationCostRecord, MarketPriceTrend
from app.models.profit import (
    FarmerCropOutcome,
    ProfitPrediction,
    RegionalCropIntention,
)
from app.models.user import FarmerProfile, User, UserRole
from app.routers.auth import create_access_token
from app.services.cultivation_cost_service import COST_CATEGORIES
from app.services.financial_decision_service import (
    financial_decision_service,
    is_reliable_financial_projection,
)
from app.services.profit_intelligence_service import profit_intelligence_service

client = TestClient(app)

_TEST_PHONES = ("+919966550001", "+919966550002")


def _cleanup(db) -> None:
    for phone in _TEST_PHONES:
        user = db.query(User).filter(User.phone_number == phone).first()
        if user is not None:
            if user.profile is not None:
                pid = user.profile.id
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
def remed_actors():
    db = SessionLocal()
    try:
        _cleanup(db)
        fa = User(phone_number="+919966550001", full_name="Rem A", role=UserRole.FARMER)
        fb = User(phone_number="+919966550002", full_name="Rem B", role=UserRole.FARMER)
        db.add_all([fa, fb])
        db.flush()
        pa = FarmerProfile(user_id=fa.id, state="Kerala", district="Palakkad")
        pb = FarmerProfile(user_id=fb.id, state="Kerala", district="Palakkad")
        db.add_all([pa, pb])
        db.commit()
        yield {
            "profile_a_id": pa.id,
            "profile_b_id": pb.id,
            "token_a": create_access_token(str(fa.id)),
            "token_b": create_access_token(str(fb.id)),
        }
    finally:
        db.rollback()
        _cleanup(db)
        db.close()


def _headers(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _seed_market_rows(db, *, commodity, district, prices, price_unit="quintal", mandi="Fixture Mandi"):
    uid = uuid.uuid4().hex[:6]
    for idx, (obs_d, modal_p) in enumerate(prices):
        db.add(
            MarketPriceTrend(
                commodity_name=commodity,
                sector="CROP",
                state="Kerala",
                district=district,
                mandi_name=mandi,
                variety="FixtureVar",
                grade="FAQ",
                arrival_date=obs_d,
                observation_date=obs_d,
                modal_price=Decimal(str(modal_p)),
                min_price=Decimal(str(max(1.0, modal_p - 200.0))),
                max_price=Decimal(str(modal_p + 200.0)),
                price_unit=price_unit,
                official_source="AGMARKNET Test Fixture",
                source_id=f"remfixture:{uid}",
                data_quality="HISTORICAL",
                validation_status="VALID",
                is_live=False,
                dedupe_key=f"rem-{uid}-{idx}-{commodity}-{obs_d.isoformat()}",
            )
        )
    db.commit()


def _full_env_kwargs(district: str) -> Dict[str, Any]:
    return dict(
        state="Kerala",
        district=district,
        taluk="Alathur",
        area_acres=1.0,
        season="VIRIPPU",
        soil_type="ALLUVIAL",
        soil_ph=6.0,
        nitrogen_kg_ha=300.0,
        phosphorus_kg_ha=20.0,
        potassium_kg_ha=200.0,
        organic_carbon_pct=0.65,
        drainage="WELL_DRAINED",
        irrigation_available=True,
        rainfall_mm=1500.0,
        temperature_c=27.5,
        humidity_pct=70.0,
        marketable_yield_pct=92.0,
        db=None,  # replaced by caller
    )


def _all_category_costs(amount: float = 1000.0):
    return [{"category": c, "amount": amount, "unit": "INR/acre"} for c in COST_CATEGORIES]


# ================================================================ P1: cost completeness


def test_single_cost_category_is_partial_not_silent_zero():
    """1 of 13 categories -> PARTIAL_COSTS, 12 UNKNOWN, never treated as ₹0."""
    db = SessionLocal()
    try:
        dist = f"RemCov1-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        res = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            farmer_costs=[{"category": "seeds_and_seedlings", "amount": 5000.0, "unit": "INR/acre"}],
            **kw,
        )
        assert res["status"] == "complete"  # still visible, not hidden
        assert res["cost_coverage_status"] == "PARTIAL_COSTS"
        assert len(res["cost_coverage"]["unknown_categories"]) == 12
        assert "seeds_and_seedlings" not in res["cost_coverage"]["unknown_categories"]
        # Missing categories must not be inside the investment total.
        assert res["cultivation_investment_inr"] == pytest.approx(5000.0, abs=1.0)
        assert is_reliable_financial_projection(res) is False
    finally:
        db.close()


def test_all_categories_covered_is_complete_costs():
    db = SessionLocal()
    try:
        dist = f"RemCov2-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        res = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            farmer_costs=_all_category_costs(1000.0),
            **kw,
        )
        assert res["cost_coverage_status"] == "COMPLETE_COSTS"
        assert res["cost_coverage"]["unknown_categories"] == []
        assert res["cost_coverage"]["valued_categories"] == 13
        # Full coverage + verified marketable yield + full env -> HIGH confidence
        # makes this a reliable projection.
        assert res["confidence_level"] in ("HIGH", "MEDIUM")
        assert is_reliable_financial_projection(res) is True
    finally:
        db.close()


def test_confirmed_zero_and_not_applicable_accounted():
    """4. Explicit zero and 5. farmer-attested N/A count as accounted, not missing."""
    db = SessionLocal()
    try:
        dist = f"RemCov3-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        costs = _all_category_costs(1000.0)
        costs = [c for c in costs if c["category"] not in ("labour", "packaging", "miscellaneous", "transportation")]
        costs.append({"category": "labour", "amount": 0.0, "unit": "INR/acre"})
        costs.append({"category": "packaging", "not_applicable": True})
        costs.append({"category": "miscellaneous", "applicable": False})
        costs.append({"category": "transportation", "amount": 500.0, "unit": "INR/acre"})
        res = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            farmer_costs=costs,
            **kw,
        )
        cov = res["cost_coverage"]
        assert res["cost_coverage_status"] == "COMPLETE_COSTS"
        assert cov["confirmed_zero_categories"] == 1
        assert cov["not_applicable_categories"] == 2
        assert cov["unknown_categories"] == []
    finally:
        db.close()


def test_confidence_and_completeness_are_independent():
    """8. COMPLETE_COSTS with LOW confidence is still not reliable."""
    db = SessionLocal()
    try:
        dist = f"RemCov4-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        kw = _full_env_kwargs(dist)
        # Strip all soil/climate evidence -> low confidence despite full costs.
        for k in ("soil_type", "soil_ph", "nitrogen_kg_ha", "phosphorus_kg_ha",
                  "potassium_kg_ha", "organic_carbon_pct", "drainage",
                  "irrigation_available", "rainfall_mm", "temperature_c", "humidity_pct"):
            kw[k] = None
        kw["db"] = db
        res = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            farmer_costs=_all_category_costs(1000.0),
            **kw,
        )
        assert res["cost_coverage_status"] == "COMPLETE_COSTS"
        assert res["confidence_level"] in ("LOW", "INSUFFICIENT", "MEDIUM")
        if res["confidence_level"] == "LOW":
            assert is_reliable_financial_projection(res) is False
    finally:
        db.close()


def test_partial_cost_crop_cannot_win_engine_recommendation():
    """7. High apparent profit from missing costs cannot take recommended_option."""
    db = SessionLocal()
    try:
        dist = f"RemCmp-{uuid.uuid4().hex[:6]}"
        today = date.today()
        for comm, price in (("Banana", 4000.0), ("Cassava / Tapioca", 9000.0)):
            _seed_market_rows(
                db, commodity=comm, district=dist,
                prices=[(today - timedelta(days=10), price), (today, price)],
            )
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        kw.pop("area_acres")
        kw["area_ha"] = 1.0
        res = financial_decision_service.compare_crops(
            crops=["Banana", "Tapioca"],
            farmer_costs_by_crop={
                "Banana": _all_category_costs(1000.0),
                # Tapioca: only one cost category -> understated costs, inflated profit
                "Tapioca": [{"category": "labour", "amount": 1000.0, "unit": "INR/acre"}],
            },
            **kw,
        )
        tapioca = next(c for c in res["ranked_crops"] + res["incomplete_or_excluded_crops"] if c["crop_id"] == "tapioca")
        banana = next(c for c in res["ranked_crops"] if c["crop_id"] == "banana")
        assert tapioca["cost_coverage_status"] == "PARTIAL_COSTS"
        assert banana["cost_coverage_status"] == "COMPLETE_COSTS"
        # Tapioca may outrank on raw profit but must never be the recommendation.
        assert res["recommended_option"] is not None
        assert res["recommended_option"]["crop_name"] == "Banana"
    finally:
        db.close()


def test_recommendation_builder_gates_and_labels_partial():
    """6/8. _build_recommendations unit-level gating."""
    reliable_item = {
        "crop_name": "ReliableCrop", "crop_id": "reliablecrop",
        "status": "complete",
        "financial_rank": 2, "expected_net_profit_inr": 50000.0,
        "roi_percentage": 50.0, "confidence_level": "HIGH",
        "cost_coverage_status": "COMPLETE_COSTS",
        "budget_feasibility": "WITHIN_BUDGET",
        "cultivation_investment_inr": 100000.0,
        "scenarios": {"conservative": {"net_profit_inr": 30000.0},
                      "expected": {"net_profit_inr": 50000.0},
                      "optimistic": {"net_profit_inr": 70000.0}},
        "risk_factors": [],
    }
    partial_item = {
        "crop_name": "PartialCrop", "crop_id": "partialcrop",
        "status": "complete",
        "financial_rank": 1, "expected_net_profit_inr": 999999.0,
        "roi_percentage": 999.0, "confidence_level": "LOW",
        "cost_coverage_status": "PARTIAL_COSTS",
        "budget_feasibility": "WITHIN_BUDGET",
        "cultivation_investment_inr": 1000.0,
        "scenarios": None, "risk_factors": ["x"],
        "cost_coverage": {"unknown_categories": ["labour", "seeds_and_seedlings"]},
    }
    rec = profit_intelligence_service._build_recommendations(
        [partial_item, reliable_item], [], budget_inr=200000.0, risk_tolerance="MEDIUM",
    )
    assert rec["best_expected_profit"]["crop_name"] == "ReliableCrop"
    assert rec["lowest_investment"]["crop_name"] == "ReliableCrop"
    assert rec["budget_compatible"]["crop_name"] == "ReliableCrop"
    assert rec["best_risk_adjusted"]["crop_name"] == "ReliableCrop"
    partial_names = [p["crop_name"] for p in rec["partial_estimates"]]
    assert "PartialCrop" in partial_names
    pe = next(p for p in rec["partial_estimates"] if p["crop_name"] == "PartialCrop")
    assert "Directional estimate only" in pe["caveat"]
    assert pe["unknown_cost_categories"] == ["labour", "seeds_and_seedlings"]


# ================================================================ P2: provenance


def test_field_provenance_survives_second_resolution():
    """SHC/weather labels forwarded via field_provenance are not degraded."""
    db = SessionLocal()
    try:
        dist = f"RemProv-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        kw["farmer_costs"] = _all_category_costs(1000.0)
        provenance = {
            "soil_ph": "SHC_LAB:HeroAG",
            "nitrogen_kg_ha": "SHC_STATUS:HIGH",
            "rainfall_mm": "HISTORICAL:weather_observations(45d)",
        }
        res = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            field_provenance=provenance,
            **kw,
        )
        env_prov = res.get("environmental_input_provenance") or {}
        assert env_prov.get("soil_ph") == "SHC_LAB:HeroAG"
        assert env_prov.get("nitrogen_kg_ha") == "SHC_STATUS:HIGH"
        assert env_prov.get("rainfall_mm") == "HISTORICAL:weather_observations(45d)"
        # Suitability factor evidence must carry the same label, not FARMER_PROVIDED.
        assert "FARMER_PROVIDED" not in str(env_prov.get("soil_ph"))
    finally:
        db.close()


def test_farmer_entered_values_stay_farmer_provided():
    """4. Without field_provenance, explicit inputs remain FARMER_PROVIDED."""
    db = SessionLocal()
    try:
        dist = f"RemProv2-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        kw["farmer_costs"] = _all_category_costs(1000.0)
        res = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana", **kw,
        )
        env_prov = res.get("environmental_input_provenance") or {}
        assert env_prov.get("soil_ph") == "FARMER_PROVIDED"
    finally:
        db.close()


def test_compare_crops_forwards_provenance_to_every_crop():
    db = SessionLocal()
    try:
        dist = f"RemProv3-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        res = financial_decision_service.compare_crops(
            crops=["Banana"],
            state="Kerala", district=dist, area_acres=1.0,
            soil_ph=6.2,
            field_provenance={"soil_ph": "ESTIMATED:SoilGrids v2.0"},
            db=db,
        )
        item = res["ranked_crops"][0] if res["ranked_crops"] else res["incomplete_or_excluded_crops"][0]
        env_prov = item.get("environmental_input_provenance") or {}
        assert env_prov.get("soil_ph") == "ESTIMATED:SoilGrids v2.0"
    finally:
        db.close()


# ================================================================ P3: regional supply privacy


def _add_intentions(db, farmer_ids, *, district, crop_id="arecanut", season="Kharif", area=1.0):
    for pid in farmer_ids:
        db.add(
            RegionalCropIntention(
                farmer_profile_id=pid, crop_id=crop_id, crop_name="Arecanut",
                state="Kerala", district=district, season=season, area_ha=area,
            )
        )
    db.commit()


def _make_farmers(db, prefix, count, district):
    ids = []
    for i in range(count):
        phone = f"+91996655{prefix}{i:03d}"
        u = db.query(User).filter(User.phone_number == phone).first()
        if u is None:
            u = User(phone_number=phone, full_name=f"{prefix}{i}", role=UserRole.FARMER)
            db.add(u)
            db.flush()
        p = db.query(FarmerProfile).filter(FarmerProfile.user_id == u.id).first()
        if p is None:
            p = FarmerProfile(user_id=u.id, state="Kerala", district=district)
            db.add(p)
            db.flush()
        ids.append(p.id)
    db.commit()
    return ids


def _cleanup_supply(db):
    db.query(RegionalCropIntention).filter(
        RegionalCropIntention.crop_id == "arecanut"
    ).delete(synchronize_session=False)
    for prefix in ("A", "B", "C", "D"):
        for i in range(6):
            phone = f"+91996655{prefix}{i:03d}"
            u = db.query(User).filter(User.phone_number == phone).first()
            if u is not None:
                db.delete(u)
    db.commit()


def test_supply_threshold_is_per_district_cohort():
    """5 farmers in district A + 4 in district B -> only A disclosed."""
    db = SessionLocal()
    try:
        _cleanup_supply(db)
        ids_a = _make_farmers(db, "A", 5, "SupplyDistA")
        ids_b = _make_farmers(db, "B", 4, "SupplyDistB")
        _add_intentions(db, ids_a, district="SupplyDistA")
        _add_intentions(db, ids_b, district="SupplyDistB")

        # Unfiltered: only the 5-farmer cohort may appear.
        res = client.get("/api/v1/profit/regional-supply")
        assert res.status_code == 200
        body = res.json()
        arecanut = [c for c in body["crops"] if c["crop_id"] == "arecanut"]
        assert arecanut, body
        assert arecanut[0]["districts"] == ["SupplyDistA"]
        assert arecanut[0]["distinct_farmers"] == 5
        assert arecanut[0]["declared_area_ha_total"] == pytest.approx(5.0)
        assert body["withheld_below_threshold"] >= 1

        # Filtered to the small cohort: nothing disclosed.
        res_b = client.get("/api/v1/profit/regional-supply", params={"district": "SupplyDistB"})
        assert res_b.status_code == 200
        assert all(c["crop_id"] != "arecanut" for c in res_b.json()["crops"])
    finally:
        _cleanup_supply(db)
        db.close()


def test_supply_cohort_split_across_districts_is_fully_suppressed():
    """3+2 farmers across two districts = two sub-threshold cohorts -> hidden."""
    db = SessionLocal()
    try:
        _cleanup_supply(db)
        ids_a = _make_farmers(db, "C", 3, "SplitDistA")
        ids_b = _make_farmers(db, "D", 2, "SplitDistB")
        _add_intentions(db, ids_a, district="SplitDistA")
        _add_intentions(db, ids_b, district="SplitDistB")

        res = client.get("/api/v1/profit/regional-supply")
        body = res.json()
        assert all(c["crop_id"] != "arecanut" for c in body["crops"])
        assert body["withheld_below_threshold"] >= 2
    finally:
        _cleanup_supply(db)
        db.close()


def test_supply_duplicate_submission_does_not_inflate():
    """5. Repeated declarations by the same farmer count once per cohort."""
    db = SessionLocal()
    try:
        _cleanup_supply(db)
        ids = _make_farmers(db, "A", 5, "DupDist")
        # Same farmer declares twice via service-level upsert path is unique;
        # simulate duplicate rows attempt -> unique constraint allows only one.
        _add_intentions(db, ids, district="DupDist")
        dup = RegionalCropIntention(
            farmer_profile_id=ids[0], crop_id="arecanut", crop_name="Arecanut",
            state="Kerala", district="DupDist", season="Kharif", area_ha=9.0,
        )
        db.add(dup)
        with pytest.raises(Exception):
            db.commit()
        db.rollback()

        res = client.get("/api/v1/profit/regional-supply", params={"district": "DupDist"})
        body = res.json()
        arecanut = [c for c in body["crops"] if c["crop_id"] == "arecanut"]
        assert arecanut
        assert arecanut[0]["distinct_farmers"] == 5
        assert arecanut[0]["declared_area_ha_total"] == pytest.approx(5.0)
    finally:
        _cleanup_supply(db)
        db.close()


# ================================================================ P4: validation & errors


def _predict_body(**over):
    body = {
        "state": "Kerala", "district": "Palakkad", "taluk": "Alathur",
        "farm_area": 2.0, "area_unit": "acres", "season": "Kharif",
        "crops": ["Paddy"],
    }
    body.update(over)
    return body


def test_predict_rejects_nonpositive_or_missing_area(remed_actors):
    client = TestClient(app)
    headers = _headers(remed_actors["token_a"])
    # Explicit zero/negative farm_area -> schema 422.
    assert client.post("/api/v1/profit/predict", json=_predict_body(farm_area=0.0), headers=headers).status_code == 422
    assert client.post("/api/v1/profit/predict", json=_predict_body(farm_area=-1.0), headers=headers).status_code == 422
    # No area at all -> service ValueError -> 422.
    body = _predict_body()
    del body["farm_area"]
    res = client.post("/api/v1/profit/predict", json=body, headers=headers)
    assert res.status_code == 422


def test_predict_explicit_area_overrides_plot(remed_actors):
    """Valid explicit farm_area wins over plot acreage."""
    db = SessionLocal()
    try:
        from app.models.farm import AgriculturalPlot
        plot = AgriculturalPlot(
            farmer_profile_id=remed_actors["profile_a_id"],
            plot_name="Test Plot", acreage=9.9,
            soil_type="ALLUVIAL", water_source="Well",
        )
        db.add(plot)
        db.commit()
        plot_id = plot.id
    finally:
        db.close()

    client = TestClient(app)
    res = client.post(
        "/api/v1/profit/predict",
        json=_predict_body(plot_id=plot_id, farm_area=2.0),
        headers=_headers(remed_actors["token_a"]),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["prediction_context"]["farm_area"]["acres"] == pytest.approx(2.0)


def test_predict_zero_acreage_plot_rejected(remed_actors):
    db = SessionLocal()
    try:
        from app.models.farm import AgriculturalPlot
        plot = AgriculturalPlot(
            farmer_profile_id=remed_actors["profile_a_id"],
            plot_name="Zero Plot", acreage=0.0,
            soil_type="ALLUVIAL", water_source="Well",
        )
        db.add(plot)
        db.commit()
        plot_id = plot.id
    finally:
        db.close()

    client = TestClient(app)
    body = _predict_body()
    del body["farm_area"]
    body["plot_id"] = plot_id
    res = client.post("/api/v1/profit/predict", json=body, headers=_headers(remed_actors["token_a"]))
    assert res.status_code == 422


def test_internal_error_does_not_leak_details(remed_actors, monkeypatch):
    """M4. Sensitive exception text must not reach the client."""
    def _boom(*a, **k):
        raise RuntimeError("psql://user:s3cr3t-db-pass@internal-host failed")

    monkeypatch.setattr(profit_intelligence_service, "predict", _boom)
    client = TestClient(app)
    res = client.post(
        "/api/v1/profit/predict",
        json=_predict_body(),
        headers=_headers(remed_actors["token_a"]),
    )
    assert res.status_code == 500
    assert "s3cr3t" not in res.text
    assert "internal-host" not in res.text
    assert "internal error" in res.json()["detail"].lower()


# ================================================================ P5: financial corrections


def test_roi_uses_total_projected_expenses():
    """L1. Substantial selling expenses must reduce ROI."""
    db = SessionLocal()
    try:
        dist = f"RemRoi-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        kw["farmer_costs"] = _all_category_costs(1000.0)
        kw["additional_selling_cost_inr"] = 50000.0
        res = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana", **kw,
        )
        net = res["expected_net_profit_inr"]
        total = res["total_costs_inr"]
        cult = res["cultivation_investment_inr"]
        assert res["roi_percentage"] == pytest.approx((net / total) * 100.0, abs=0.15)
        assert res["roi_on_cultivation_investment_percentage"] == pytest.approx(
            (net / cult) * 100.0, abs=0.15
        )
        # With large selling costs the two definitions must differ materially.
        assert res["roi_percentage"] < res["roi_on_cultivation_investment_percentage"]
    finally:
        db.close()


def test_scenario_costs_scale_freight_with_yield():
    """L2. Post-harvest freight must differ across yield scenarios."""
    db = SessionLocal()
    try:
        dist = f"RemFrt-{uuid.uuid4().hex[:6]}"
        today = date.today()
        _seed_market_rows(
            db, commodity="Banana", district=dist,
            prices=[
                (today - timedelta(days=20), 3500.0),
                (today - timedelta(days=10), 4000.0),
                (today, 4500.0),
            ],
        )
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        kw["farmer_costs"] = _all_category_costs(1000.0)
        # Remove transportation from farmer costs so freight is computed in
        # the selling phase (double-count protection still applies).
        kw["farmer_costs"] = [c for c in kw["farmer_costs"] if c["category"] != "transportation"]
        from app.models.economics import FuelPriceIndex
        db.add(FuelPriceIndex(state="Kerala", district=dist, diesel_rate_per_liter=95.0,
                              petrol_rate_per_liter=105.0, effective_date=date.today(),
                              official_source="PPAC Test Fixture"))
        db.flush()
        kw["mandi_distance_km"] = 30.0
        kw.update(vehicle_capacity_tonnes=1.0, vehicle_efficiency_km_per_litre=8.0)
        res = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana", **kw,
        )
        assert res["scenarios_status"] == "available"
        sc = res["scenarios"]
        # Freight scales with marketable tonnage -> conservative cheapest,
        # optimistic most expensive.
        assert sc["conservative"]["total_costs_inr"] < sc["expected"]["total_costs_inr"] < sc["optimistic"]["total_costs_inr"]
        # And transport was NOT double counted inside cultivation.
        assert res["transport_included_in_cultivation"] is False
    finally:
        db.close()


def test_season_reaches_cultivation_cost_engine():
    """L3. Seasonal cost benchmarks must influence the estimate."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        dist = f"RemSea-{uid}"
        today = date.today()
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(today, 4000.0)])
        # Season-specific labour benchmark vs season-agnostic one.
        for season, amount in (("RABI", 50000.0), (None, 10000.0)):
            db.add(CultivationCostRecord(
                crop="Banana", cost_category="labour", amount=Decimal(str(amount)),
                unit="INR/acre", state="Kerala", district=dist,
                effective_date=today, season=season,
                source="Fixture DES", data_quality="HISTORICAL",
                validation_status="VALID", dedupe_key=f"remsea-{uid}-{season}",
            ))
        db.commit()

        kw = _full_env_kwargs(dist)
        kw["db"] = db
        kw["season"] = "RABI"
        kw["farmer_costs"] = []  # force DB benchmarks
        res_rabi = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana", **kw,
        )
        kw["season"] = "KHARIF"  # no matching season -> falls back to None-season record
        res_kharif = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana", **kw,
        )
        assert res_rabi["cultivation_investment_inr"] > res_kharif["cultivation_investment_inr"]
        diff = res_rabi["cultivation_investment_inr"] - res_kharif["cultivation_investment_inr"]
        # 40000 INR/acre difference * 1.0 acre fixture area
        assert diff == pytest.approx(40000.0, rel=0.02)
    finally:
        db.close()


# ================================================================ P6: low-priority hardening


def test_crop_names_deduplicated_case_insensitive():
    """L4."""
    db = SessionLocal()
    try:
        dist = f"RemDup-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        res = financial_decision_service.compare_crops(
            crops=["Banana", "banana", " BANANA "],
            state="Kerala", district=dist, area_acres=1.0, db=db,
        )
        names = [c["crop_name"] for c in res["ranked_crops"] + res["incomplete_or_excluded_crops"]]
        assert names.count("Banana") == 1
    finally:
        db.close()


def test_selling_costs_by_crop_override():
    """L5. Per-crop selling costs override the global default."""
    db = SessionLocal()
    try:
        dist = f"RemSell-{uuid.uuid4().hex[:6]}"
        today = date.today()
        for comm in ("Banana", "Cassava / Tapioca"):
            _seed_market_rows(db, commodity=comm, district=dist,
                              prices=[(today, 3000.0)])
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        kw.pop("area_acres")
        kw["area_ha"] = 1.0
        kw["farmer_costs_by_crop"] = {
            "Banana": _all_category_costs(1000.0),
            "Tapioca": _all_category_costs(1000.0),
        }
        res = financial_decision_service.compare_crops(
            crops=["Banana", "Tapioca"],
            additional_selling_cost_inr=1000.0,
            additional_selling_costs_by_crop={"Banana": 9000.0},
            **kw,
        )
        banana = next(c for c in res["ranked_crops"] if c["crop_id"] == "banana")
        tapioca = next(c for c in res["ranked_crops"] if c["crop_id"] == "tapioca")
        # Banana's total costs must exceed Tapioca's by exactly 8000 (9000-1000).
        assert banana["total_costs_inr"] - tapioca["total_costs_inr"] == pytest.approx(8000.0, abs=0.5)
    finally:
        db.close()


def test_prediction_detail_includes_request_snapshot(remed_actors):
    """L6."""
    client = TestClient(app)
    headers = _headers(remed_actors["token_a"])
    res = client.post("/api/v1/profit/predict", json=_predict_body(), headers=headers)
    assert res.status_code == 200, res.text
    pred_id = res.json()["prediction_id"]
    detail = client.get(f"/api/v1/profit/predictions/{pred_id}", headers=headers)
    assert detail.status_code == 200
    snap = detail.json()["request_snapshot"]
    assert snap["farm_area"] == pytest.approx(2.0)
    assert snap["season"] == "Kharif"


def test_actuals_payload_size_limited(remed_actors):
    """L7."""
    client = TestClient(app)
    headers = _headers(remed_actors["token_a"])
    big = {f"k{i}": "x" * 100 for i in range(65)}
    res = client.post(
        "/api/v1/profit/outcomes",
        json={"crop_name": "Paddy", "actuals": big},
        headers=headers,
    )
    assert res.status_code == 422


def test_outcome_crop_name_canonicalized(remed_actors):
    """L8. Free-text crop names resolve to canonical profile names."""
    client = TestClient(app)
    headers = _headers(remed_actors["token_a"])
    res = client.post(
        "/api/v1/profit/outcomes",
        json={"crop_name": "paddy", "actuals": {"net_profit_inr": 1000.0}},
        headers=headers,
    )
    assert res.status_code == 201, res.text
    assert res.json()["crop_name"] == "Paddy"


# ================================================================ review follow-ups


def test_no_reliable_crop_means_no_recommended_option():
    """Every candidate PARTIAL_COSTS -> recommended_option must be None."""
    db = SessionLocal()
    try:
        dist = f"RemNoRec-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        res = financial_decision_service.compare_crops(
            crops=["Banana"],
            state="Kerala", district=dist, area_acres=1.0,
            farmer_costs_by_crop={
                "Banana": [{"category": "seeds_and_seedlings", "amount": 5000.0}],
            },
            db=db,
        )
        assert res["ranked_crops"], "crop should still be visible as complete-status"
        assert all(c["cost_coverage_status"] == "PARTIAL_COSTS" for c in res["ranked_crops"])
        assert res["recommended_option"] is None
        assert "CAUTION" in res["recommendation_summary"]
        assert "NOT a reliable recommendation" in res["recommendation_summary"]
    finally:
        db.close()


def test_predicted_history_has_no_recommended_crop_when_all_partial(remed_actors):
    """Persisted recommended_crop_name must be None when nothing is reliable."""
    client = TestClient(app)
    headers = _headers(remed_actors["token_a"])
    res = client.post(
        "/api/v1/profit/predict",
        json=_predict_body(
            crops=["Paddy"],
            farmer_costs_by_crop={
                "Paddy": [{"category": "seeds_and_seedlings", "amount": 5000.0}],
            },
        ),
        headers=headers,
    )
    # Paddy may be incomplete (no market data) or partial-cost complete; in
    # either case no reliable recommendation may be stored.
    assert res.status_code == 200, res.text
    body = res.json()
    comparison = body.get("comparison") or {}
    assert (comparison.get("recommended_option") or None) is None
    hist = client.get("/api/v1/profit/predictions", headers=headers)
    assert hist.status_code == 200
    items = hist.json()["predictions"]
    assert items, "expected at least one stored prediction"
    assert items[0]["recommended_crop_name"] is None


def test_missing_area_rejected_before_cost_classification():
    """Unresolved totals cannot reach coverage classification: missing area
    is rejected up front, and the CONFIRMED_ZERO branch additionally requires
    an explicitly resolved zero total_cost_inr (defensive guard)."""
    db = SessionLocal()
    try:
        dist = f"RemZero-{uuid.uuid4().hex[:6]}"
        _seed_market_rows(db, commodity="Banana", district=dist,
                          prices=[(date.today(), 4000.0)])
        kw = _full_env_kwargs(dist)
        kw["db"] = db
        kw.pop("area_acres")
        kw.pop("area_ha", None)
        with pytest.raises(ValueError, match="Farm area"):
            financial_decision_service.evaluate_crop_financials(
                crop_name="Banana",
                farmer_costs=[{"category": "seeds_and_seedlings", "amount": 5000.0}],
                **kw,
            )
    finally:
        db.close()


def test_regional_supply_ilike_wildcards_are_literal():
    """User-supplied % and _ must not broaden district matching."""
    db = SessionLocal()
    try:
        _cleanup_supply(db)
        ids = _make_farmers(db, "A", 5, "TestXDist")
        _add_intentions(db, ids, district="TestXDist")

        # 'Test_Dist' would match 'TestXDist' if '_' were a wildcard.
        res = client.get("/api/v1/profit/regional-supply", params={"district": "Test_Dist"})
        assert res.status_code == 200
        assert all(c["crop_id"] != "arecanut" for c in res.json()["crops"])

        # '%' would match every district if unescaped.
        res_pct = client.get("/api/v1/profit/regional-supply", params={"district": "%"})
        assert res_pct.status_code == 200
        assert all(c["crop_id"] != "arecanut" for c in res_pct.json()["crops"])

        # Literal match still works.
        res_ok = client.get("/api/v1/profit/regional-supply", params={"district": "TestXDist"})
        assert any(c["crop_id"] == "arecanut" for c in res_ok.json()["crops"])
    finally:
        _cleanup_supply(db)
        db.close()
