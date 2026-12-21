"""Comprehensive software & integration tests for Phase 5 Integrated Financial Decision Engine.

All market, cost, soil, and forecast rows used here are explicitly labeled synthetic test fixtures
inside the disposable hermetic SQLite database (conftest.py), distinct from live field validation.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import uuid
import pytest
from fastapi.testclient import TestClient

from app.core.database import SessionLocal
from app.main import app
from app.models.economics import CultivationCostRecord, MarketPriceTrend
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory
from app.services.cultivation_cost_service import COST_CATEGORIES
from app.services.forecast_evaluation import ACTUAL_EVALUATION_VERSION, evaluate_matured
from app.services.financial_decision_service import (
    convert_tonnes_to_price_unit,
    financial_decision_service,
    reconcile_and_evaluate_forecasts,
)

client = TestClient(app)


def _seed_market_rows(
    db,
    *,
    commodity: str,
    district: str,
    mandi: str,
    prices: list[tuple[date, float]],
    price_unit: str = "quintal",
):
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
                source_id=f"fixture:{uid}",
                data_quality="HISTORICAL",
                validation_status="VALID",
                is_live=False,
                dedupe_key=f"p5-{uid}-{idx}-{commodity}-{obs_d.isoformat()}",
            )
        )
    db.commit()


def test_production_unit_conversions_and_incompatible_units():
    """1 & 12. Verifies mass unit conversions and rejection of non-mass units like piece/bunch."""
    assert convert_tonnes_to_price_unit(Decimal("2.5"), "quintal") == Decimal("25.0000")
    assert convert_tonnes_to_price_unit(Decimal("2.5"), "kg") == Decimal("2500.0000")
    assert convert_tonnes_to_price_unit(Decimal("2.5"), "tonne") == Decimal("2.5000")
    assert convert_tonnes_to_price_unit(Decimal("2.5"), "piece") is None
    assert convert_tonnes_to_price_unit(Decimal("2.5"), "bunch") is None


def test_forecast_cannot_borrow_freshness_from_another_mandi(monkeypatch):
    from app.intelligence.decision.catalog_adapter import KAU_ICAR_SUPPLEMENTAL_METADATA
    from app.services.financial_decision_service import price_forecaster_service, today_ist

    today = today_ist()
    target = today + timedelta(days=KAU_ICAR_SUPPLEMENTAL_METADATA["banana"]["duration_days_typical"])
    district = f"Fixture-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(price_forecaster_service, "forecast_harvest_price", lambda **kwargs: {
        "status": "available", "expected_price": 3000, "price_unit": "quintal",
        "harvest_date": target.isoformat(), "market": "Fixture A",
    })
    with SessionLocal() as db:
        for market, expected_stale in [("Fixture B", None), ("Fixture A", False)]:
            _seed_market_rows(db, commodity="Banana", district=district, mandi=market,
                              prices=[(today, 3000.0)])
            price = financial_decision_service._resolve_market_price(
                db=db, crop_name="Banana", canonical_market_name="Banana",
                state="Kerala", district=district,
            )
            assert price["is_stale"] is expected_stale


def test_revenue_cost_no_double_counting_profit_roi_breakeven():
    """2, 3, 4, 5, 6. Tests exact Decimal revenue, no transport double-counting, profit, ROI, break-even."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        dist = f"PalakkadFin-{uid}"
        today = date.today()
        # 1 observation date -> scenarios_status should stay insufficient_historical_data
        _seed_market_rows(
            db,
            commodity="Banana",
            district=dist,
            mandi="Kollengode Fixture",
            prices=[(today, 4000.0)],
            price_unit="quintal",
        )

        # Case A: Transportation INCLUDED in farmer cultivation costs -> must NOT add mandi_distance_km freight again
        costs_with_transport = [
            {"category": "land_preparation", "amount": 10000.0, "unit": "INR/acre"},
            {"category": "seeds_and_seedlings", "amount": 25000.0, "unit": "INR/acre"},
            {"category": "labour", "amount": 40000.0, "unit": "INR/acre"},
            {"category": "transportation", "amount": 5000.0, "unit": "INR/acre"},
        ]
        res_a = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            district=dist,
            area_ha=1.0,  # 2.4710538 acres
            soil_type="ALLUVIAL",
            soil_ph=6.0,
            irrigation_available=True,
            drainage="MODERATE",
            season="VIRIPPU",
            farmer_costs=costs_with_transport,
            mandi_distance_km=25.0,
            marketable_yield_pct=90.0,
            additional_selling_cost_inr=1000.0,
            db=db,
        )
        assert res_a["status"] == "complete"
        assert res_a["transport_included_in_cultivation"] is True
        assert res_a["cost_sources"]["transportation"] == "FARMER_PROVIDED"
        assert res_a["cost_items_inr"]["transportation"] == res_a["included_transport_inr"]
        for marker in ({"not_applicable": True}, {"applicable": False}):
            exempt = financial_decision_service.evaluate_crop_financials(
                crop_name="Banana", district=dist, area_ha=1.0, soil_type="ALLUVIAL",
                soil_ph=6.0, irrigation_available=True, drainage="MODERATE", season="VIRIPPU",
                farmer_costs=costs_with_transport[:-1] + [{"category": "transportation", **marker}],
                mandi_distance_km=25.0, marketable_yield_pct=90.0,
                additional_selling_cost_inr=1000.0, db=db,
            )
            assert exempt["transport_included_in_cultivation"] is False
            assert exempt["additional_selling_expenses_inr"] == 1000.0
        # Additional selling expenses must ONLY be the explicit ₹1,000, NOT ₹1,000 + freight!
        assert res_a["additional_selling_expenses_inr"] == 1000.0
        assert res_a["scenarios_status"] == "insufficient_historical_data"
        assert res_a["scenarios"] is None

        # Verify math relationships
        assert res_a["expected_revenue_inr"] == pytest.approx(
            res_a["marketable_production_in_price_unit"] * 4000.0, abs=1.0
        )
        assert res_a["expected_net_profit_inr"] == pytest.approx(
            res_a["expected_revenue_inr"] - res_a["total_costs_inr"], abs=0.05
        )
        assert res_a["break_even_price_per_unit"] == pytest.approx(
            res_a["total_costs_inr"] / res_a["marketable_production_in_price_unit"], abs=0.05
        )
        # ROI is defined on TOTAL projected expenses (cultivation + selling);
        # the cultivation-investment-only variant is kept under an explicit name.
        expected_roi = (res_a["expected_net_profit_inr"] / res_a["total_costs_inr"]) * 100.0
        assert res_a["roi_percentage"] == pytest.approx(expected_roi, abs=0.2)
        expected_roi_cult = (res_a["expected_net_profit_inr"] / res_a["cultivation_investment_inr"]) * 100.0
        assert res_a["roi_on_cultivation_investment_percentage"] == pytest.approx(expected_roi_cult, abs=0.2)

        # Case B: Transportation NOT in cultivation costs -> post-harvest freight IS added cleanly once
        costs_no_transport = [c for c in costs_with_transport if c["category"] != "transportation"]
        from app.models.economics import FuelPriceIndex
        db.add(FuelPriceIndex(state="Kerala", district=dist, diesel_rate_per_liter=95.0,
                              petrol_rate_per_liter=105.0, effective_date=date.today(),
                              official_source="PPAC Test Fixture"))
        db.flush()
        res_b = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            district=dist,
            area_ha=1.0,
            farmer_costs=costs_no_transport,
            vehicle_capacity_tonnes=1.0, vehicle_efficiency_km_per_litre=8.0,
            mandi_distance_km=25.0,
            marketable_yield_pct=90.0,
            additional_selling_cost_inr=1000.0,
            db=db,
        )
        assert res_b["transport_included_in_cultivation"] is False
        assert res_b["additional_selling_expenses_inr"] > 1000.0

        # Zero cultivation cost gives null ROI (no division by zero)
        res_zero_inv = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            district=dist,
            area_acres=1.0,
            farmer_costs=[{"category": "labour", "amount": 0.0, "unit": "INR/acre"}],
            db=db,
        )
        assert res_zero_inv["status"] == "complete"
        assert res_zero_inv["roi_percentage"] is None
    finally:
        db.close()


def test_missing_price_yield_cost_and_incompatible_unit_handling():
    """7, 8, 9, 12. Missing prices, missing tonnes/ha yield (Coconut), 0 itemized costs, and incompatible units fail cleanly."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        dist = f"PalakkadMiss-{uid}"

        # 7. Missing market price -> incomplete_data, null revenue/profit/break-even
        res_no_price = financial_decision_service.evaluate_crop_financials(
            crop_name="Paddy",
            district=dist,
            area_acres=1.0,
            allow_scale_of_finance_estimates=True,
            db=db,
        )
        assert res_no_price["status"] == "incomplete_data"
        assert res_no_price["expected_revenue_inr"] is None
        assert res_no_price["expected_net_profit_inr"] is None
        assert res_no_price["break_even_price_per_unit"] is None
        assert "market_selling_price" in res_no_price["missing_information"]

        # 8. Coconut standardized tonnes/ha yield missing even if price present
        _seed_market_rows(
            db,
            commodity="Coconut",
            district=dist,
            mandi="Alathur Fixture",
            prices=[(date.today(), 3200.0)],
            price_unit="quintal",
        )
        res_coco = financial_decision_service.evaluate_crop_financials(
            crop_name="Coconut",
            district=dist,
            area_acres=1.0,
            allow_scale_of_finance_estimates=True,
            db=db,
        )
        assert res_coco["status"] == "incomplete_data"
        assert "standardized_tonnes_per_ha_yield" in res_coco["missing_information"]

        # 9. Missing all itemized costs (allow_scale_of_finance_estimates=False) must NOT compute fake ₹0-cost profit
        _seed_market_rows(
            db,
            commodity="Tapioca",
            district=dist,
            mandi="Alathur Fixture",
            prices=[(date.today(), 2700.0)],
            price_unit="quintal",
        )
        res_no_cost = financial_decision_service.evaluate_crop_financials(
            crop_name="Tapioca",
            district=dist,
            area_acres=1.0,
            allow_scale_of_finance_estimates=False,
            db=db,
        )
        assert res_no_cost["status"] == "incomplete_data"
        assert "itemized_cultivation_costs" in res_no_cost["missing_information"]
        assert res_no_cost["expected_net_profit_inr"] is None

        # 12. Unsupported price unit ('piece') -> unsupported_unit
        _seed_market_rows(
            db,
            commodity="Banana",
            district=dist,
            mandi="Alathur Fixture",
            prices=[(date.today(), 15.0)],
            price_unit="piece",
        )
        res_unit = financial_decision_service.evaluate_crop_financials(
            crop_name="Banana",
            district=dist,
            area_acres=1.0,
            allow_scale_of_finance_estimates=True,
            db=db,
        )
        assert res_unit["status"] == "unsupported_unit"
        assert res_unit["expected_revenue_inr"] is None
    finally:
        db.close()


def test_farmer_cost_precedence_and_marketable_assumption_confidence():
    """10 & 14. Farmer costs override DB costs; unverified marketable yield keeps confidence below HIGH."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        dist = f"PalakkadPrec-{uid}"
        today = date.today()
        _seed_market_rows(
            db,
            commodity="Cassava / Tapioca",
            district=dist,
            mandi="Kollengode Fixture",
            prices=[
                (today - timedelta(days=20), 2400.0),
                (today - timedelta(days=10), 2600.0),
                (today, 2800.0),
            ],
            price_unit="quintal",
        )
        db.add(
            CultivationCostRecord(
                crop="Tapioca",
                cost_category="labour",
                amount=Decimal("50000.00"),
                unit="INR/acre",
                state="Kerala",
                district=dist,
                effective_date=today,
                source="Fixture DES",
                data_quality="HISTORICAL",
                validation_status="VALID",
                dedupe_key=f"p5-prec-{uid}",
            )
        )
        db.commit()

        # Full soil/climate inputs + 10 farmer categories overriding DB labour (50k -> 30k)
        farmer_costs = [{"category": c, "amount": 3000.0, "unit": "INR/acre"} for c in COST_CATEGORIES[:10]]
        farmer_costs[6] = {"category": "labour", "amount": 30000.0, "unit": "INR/acre"}

        # With assumed marketable yield -> confidence cannot be HIGH (capped MEDIUM)
        res_assumed = financial_decision_service.evaluate_crop_financials(
            crop_name="Tapioca",
            district=dist,
            area_acres=1.0,
            soil_type="LATERITE",
            soil_ph=5.8,
            nitrogen_kg_ha=300.0,
            phosphorus_kg_ha=20.0,
            potassium_kg_ha=200.0,
            organic_carbon_pct=0.65,
            drainage="WELL_DRAINED",
            irrigation_available=False,
            rainfall_mm=1400.0,
            temperature_c=27.5,
            humidity_pct=70.0,
            season="VIRIPPU",
            farmer_costs=farmer_costs,
            db=db,
        )
        assert res_assumed["cultivation_investment_inr"] == 57000.0  # 9 * 3000 + 30000 (NOT 50000)
        assert res_assumed["marketable_yield_source"] == "DOCUMENTED_ASSUMPTION"
        assert res_assumed["confidence_level"] == "MEDIUM"

        # With farmer-verified marketable yield -> HIGH confidence & empirical scenarios available!
        res_verified = financial_decision_service.evaluate_crop_financials(
            crop_name="Tapioca",
            district=dist,
            area_acres=1.0,
            soil_type="LATERITE",
            soil_ph=5.8,
            nitrogen_kg_ha=300.0,
            phosphorus_kg_ha=20.0,
            potassium_kg_ha=200.0,
            organic_carbon_pct=0.65,
            drainage="WELL_DRAINED",
            irrigation_available=False,
            rainfall_mm=1400.0,
            temperature_c=27.5,
            humidity_pct=70.0,
            season="VIRIPPU",
            farmer_costs=farmer_costs,
            marketable_yield_pct=92.0,
            db=db,
        )
        assert res_verified["confidence_level"] == "HIGH"
        assert res_verified["scenarios_status"] == "available"
        cons = res_verified["scenarios"]["conservative"]
        exp = res_verified["scenarios"]["expected"]
        opt = res_verified["scenarios"]["optimistic"]
        assert cons["net_profit_inr"] < exp["net_profit_inr"] < opt["net_profit_inr"]
    finally:
        db.close()


def test_crop_comparison_ranking_and_api_validation():
    """11, 13, 15, 16. Compares Banana, Tapioca, Paddy, Coconut: incomplete ranked separately, suitability distinct from profit."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        dist = f"PalakkadCmp-{uid}"
        today = date.today()
        # Give Banana & Tapioca 3 historical dates so scenarios compute cleanly; leave Paddy without price!
        _seed_market_rows(
            db,
            commodity="Banana",
            district=dist,
            mandi="Kollengode Fixture",
            prices=[
                (today - timedelta(days=20), 4200.0),
                (today - timedelta(days=10), 4500.0),
                (today, 4800.0),
            ],
        )
        _seed_market_rows(
            db,
            commodity="Cassava / Tapioca",
            district=dist,
            mandi="Kollengode Fixture",
            prices=[
                (today - timedelta(days=20), 2400.0),
                (today - timedelta(days=10), 2550.0),
                (today, 2700.0),
            ],
        )

        # Temporarily evaluate via API endpoint (using Banana, Tapioca, Paddy, Coconut)
        resp = client.post(
            "/api/v1/financial/compare-crops",
            json={
                "state": "Kerala",
                "district": dist,
                "farm_area": 1.0,
                "area_unit": "hectares",
                "season": "VIRIPPU",
                "crops": ["Banana", "Tapioca", "Paddy", "Coconut"],
                "soil_info": {"soil_type": "ALLUVIAL", "soil_ph": 6.0, "drainage": "WELL_DRAINED"},
                "water_availability": {"irrigation_available": True, "rainfall_mm": 1500.0, "temperature_c": 27.5},
                "allow_scale_of_finance_estimates": True,
                "marketable_yield_pct": 92.0,
            },
        )
        # Note: TestClient opens its own request session to the same SQLite test DB
        assert resp.status_code == 200
        data = resp.json()
        assert data["complete_count"] == 2  # Banana & Tapioca
        assert data["incomplete_count"] == 2  # Paddy (no market price) & Coconut (no t/ha yield)
        assert data["ranked_crops"][0]["financial_rank"] == 1
        assert data["ranked_crops"][1]["financial_rank"] == 2
        assert data["ranked_crops"][0]["expected_net_profit_inr"] >= data["ranked_crops"][1]["expected_net_profit_inr"]
        # Suitability & profitability remain separate fields
        assert "suitability_score" in data["ranked_crops"][0]
        assert data["recommended_option"] is not None

        # 11 & 16. Invalid area / unsupported crop return HTTP 422
        bad_area = client.post(
            "/api/v1/financial/compare-crops",
            json={"district": "Palakkad", "farm_area": -1.0, "area_unit": "acres"},
        )
        assert bad_area.status_code == 422

        bad_crop = client.post(
            "/api/v1/financial/compare-crops",
            json={"district": "Palakkad", "farm_area": 1.0, "area_unit": "acres", "crops": ["Saffron"]},
        )
        assert bad_crop.status_code == 422
    finally:
        db.close()


def test_monthly_forecast_evaluation_aggregates_target_period_after_close():
    db = SessionLocal()
    try:
        today = date.today()
        current_month_start = date(today.year, today.month, 1)
        target_end = current_month_start - timedelta(days=1)
        target_start = date(target_end.year, target_end.month, 1)
        origin = target_start - timedelta(days=30)
        uid = uuid.uuid4().hex[:8]
        district = f"MonthlyForecast-{uid}"

        model = ForecastModelVersion(
            model_name="seasonal_naive",
            model_version=f"monthly-eval-{uid}",
            commodity_name="Banana",
            district=district,
            market_name="ALL",
            price_unit="quintal",
            frequency="monthly",
            horizon=1,
            matured_forecasts=7,
            observed_mae=999.0,
            passed_validation_gate=True,
            deployment_status="CANDIDATE",
        )
        db.add(model)
        db.flush()
        forecast = PriceForecastHistory(
            model_version_id=model.id,
            commodity_name="Banana",
            district=district,
            market_name="ALL",
            price_unit="quintal",
            frequency="monthly",
            horizon=1,
            origin_date=origin,
            target_date=target_start,
            expected_price=Decimal("200.00"),
            actual_price=Decimal("100.00"),
            actual_evaluation_version="legacy_unverified",
            status="EVALUATED",
            created_at=datetime(origin.year, origin.month, origin.day, 12, tzinfo=timezone.utc),
        )
        db.add(forecast)
        repeated_forecast = PriceForecastHistory(
            model_version_id=model.id,
            commodity_name="Banana",
            district=district,
            market_name="ALL",
            price_unit="quintal",
            frequency="monthly",
            horizon=1,
            origin_date=origin,
            target_date=target_start,
            expected_price=Decimal("200.00"),
            status="AVAILABLE",
            created_at=forecast.created_at,
        )
        db.add(repeated_forecast)
        # A retrospective forecast for the same target must not replace the genuine pre-target run.
        retrospective_forecast = PriceForecastHistory(
            model_version_id=model.id,
            commodity_name="Banana",
            district=district,
            market_name="ALL",
            price_unit="quintal",
            frequency="monthly",
            horizon=1,
            origin_date=origin,
            target_date=target_start,
            expected_price=Decimal("999.00"),
            status="AVAILABLE",
            created_at=datetime.now(timezone.utc),
        )
        db.add(retrospective_forecast)
        uid_rows = uuid.uuid4().hex[:8]
        for idx, (observed_on, price, arrivals) in enumerate([
            (target_start + timedelta(days=4), 100.0, 1.0),
            (target_start + timedelta(days=10), 300.0, 3.0),
            (target_end + timedelta(days=1), 999.0, 100.0),
        ]):
            db.add(MarketPriceTrend(
                commodity_name="Banana",
                sector="CROP",
                state="Kerala",
                district=district,
                mandi_name=f"Market-{idx}",
                variety="FixtureVar",
                grade="FAQ",
                arrival_date=observed_on,
                observation_date=observed_on,
                arrival_quantity=arrivals,
                modal_price=Decimal(str(price)),
                min_price=Decimal(str(max(1.0, price - 10.0))),
                max_price=Decimal(str(price + 10.0)),
                price_unit="quintal",
                official_source="AGMARKNET Test Fixture",
                source_id=f"fixture:{uid_rows}",
                data_quality="HISTORICAL",
                validation_status="VALID",
                is_live=False,
                dedupe_key=f"monthly-eval-{uid_rows}-{idx}",
            ))
        db.commit()

        history_response = client.get(
            "/api/v1/models/predictions", params={"district": district}
        )
        assert history_response.status_code == 200
        legacy_history = next(
            row for row in history_response.json()["predictions"]
            if row["id"] == forecast.id
        )
        assert legacy_history["actual_price"] is None
        assert legacy_history["actual_price_status"] == "LEGACY_UNVERIFIED"
        retrospective_history = next(
            row for row in history_response.json()["predictions"]
            if row["id"] == retrospective_forecast.id
        )
        assert retrospective_history["actual_price"] is None
        assert retrospective_history["actual_price_status"] == "PENDING"

        before_period_close = reconcile_and_evaluate_forecasts(
            db,
            commodity="Banana",
            district=district,
            as_of_date=target_start + timedelta(days=10),
        )
        assert before_period_close["sample_count"] == 0

        reconciled = reconcile_and_evaluate_forecasts(
            db,
            commodity="Banana",
            district=district,
            as_of_date=target_end,
        )
        assert reconciled["sample_count"] == 1
        assert reconciled["records"][0]["actual_observed_price"] == 250.0
        assert reconciled["records"][0]["actual_observed_price"] != 999.0

        matured = evaluate_matured(db)
        assert matured["new_actuals"] == 1
        assert forecast.status == "EVALUATED"
        assert float(forecast.actual_price) == 250.0
        assert forecast.actual_evaluation_version == ACTUAL_EVALUATION_VERSION
        assert float(repeated_forecast.actual_price) == 250.0
        assert repeated_forecast.actual_evaluation_version == ACTUAL_EVALUATION_VERSION
        refreshed_history = client.get(
            "/api/v1/models/predictions", params={"district": district}
        ).json()["predictions"]
        verified_row = next(row for row in refreshed_history if row["id"] == forecast.id)
        assert verified_row["actual_price"] == 250.0
        assert verified_row["actual_price_status"] == "VERIFIED"
        assert model.matured_forecasts == 1
        assert model.observed_mae == 50.0
    finally:
        db.close()


def test_forecast_evaluation_prevents_future_leakage_and_enforces_min_samples():
    """17. Enforces pre-target issuance, closed target periods, deduplication, and sample threshold."""
    db = SessionLocal()
    try:
        uid = uuid.uuid4().hex[:6]
        dist = f"PalakkadFc-{uid}"
        base_d = date(2026, 10, 1)

        mv = ForecastModelVersion(
            model_name="seasonal_naive",
            model_version=f"v2-test-{uid}",
            commodity_name="Banana",
            district=dist,
            market_name="ALL",
            price_unit="quintal",
            frequency="weekly",
            horizon=1,
            passed_validation_gate=True,
            deployment_status="VALIDATED",
        )
        db.add(mv)
        db.flush()

        # Seed actual weekly prices plus repeated, lookahead, and future forecast records.
        # The repeated request shares one target period and must count as one sample.
        _seed_market_rows(
            db,
            commodity="Banana",
            district=dist,
            mandi="Palakkad Mandi",
            prices=[
                (base_d + timedelta(days=7), 3000.0),
                (base_d + timedelta(days=14), 3200.0),
                (base_d + timedelta(days=21), 3100.0),
                (base_d + timedelta(days=35), 4900.0),  # future outcome past cutoff!
            ],
        )
        # Forecast records
        rows = [
            # 3 valid causal matured forecasts on or before 2026-10-25
            PriceForecastHistory(
                model_version_id=mv.id, commodity_name="Banana", district=dist, market_name="ALL",
                price_unit="quintal", frequency="weekly", horizon=1,
                origin_date=base_d, target_date=base_d + timedelta(days=7),
                expected_price=Decimal("2900.00"), lower_prediction_bound=Decimal("2700.00"), upper_prediction_bound=Decimal("3100.00"),
                status="AVAILABLE",
                created_at=datetime(2026, 10, 2, 9, tzinfo=timezone.utc),
            ),
            # Repeated API request for the same target must not inflate sample count.
            PriceForecastHistory(
                model_version_id=mv.id, commodity_name="Banana", district=dist, market_name="ALL",
                price_unit="quintal", frequency="weekly", horizon=1,
                origin_date=base_d, target_date=base_d + timedelta(days=7),
                expected_price=Decimal("2900.00"), lower_prediction_bound=Decimal("2700.00"), upper_prediction_bound=Decimal("3100.00"),
                status="AVAILABLE",
                created_at=datetime(2026, 10, 3, 9, tzinfo=timezone.utc),
            ),
            PriceForecastHistory(
                model_version_id=mv.id, commodity_name="Banana", district=dist, market_name="ALL",
                price_unit="quintal", frequency="weekly", horizon=1,
                origin_date=base_d + timedelta(days=7), target_date=base_d + timedelta(days=14),
                expected_price=Decimal("3100.00"), lower_prediction_bound=Decimal("2900.00"), upper_prediction_bound=Decimal("3300.00"),
                status="AVAILABLE",
                created_at=datetime(2026, 10, 9, 9, tzinfo=timezone.utc),
            ),
            PriceForecastHistory(
                model_version_id=mv.id, commodity_name="Banana", district=dist, market_name="ALL",
                price_unit="quintal", frequency="weekly", horizon=1,
                origin_date=base_d + timedelta(days=14), target_date=base_d + timedelta(days=21),
                expected_price=Decimal("3200.00"), lower_prediction_bound=Decimal("3000.00"), upper_prediction_bound=Decimal("3400.00"),
                status="AVAILABLE",
                created_at=datetime(2026, 10, 16, 9, tzinfo=timezone.utc),
            ),
            # Lookahead leak row (origin == target) -> must be excluded!
            PriceForecastHistory(
                model_version_id=mv.id, commodity_name="Banana", district=dist, market_name="ALL",
                price_unit="quintal", frequency="weekly", horizon=1,
                origin_date=base_d + timedelta(days=21), target_date=base_d + timedelta(days=21),
                expected_price=Decimal("3100.00"),
                status="AVAILABLE",
                created_at=datetime(2026, 10, 20, 9, tzinfo=timezone.utc),
            ),
            # Future row past cutoff (2026-11-05) -> must NOT leak when as_of_date = 2026-10-25.
            PriceForecastHistory(
                model_version_id=mv.id, commodity_name="Banana", district=dist, market_name="ALL",
                price_unit="quintal", frequency="weekly", horizon=1,
                origin_date=base_d + timedelta(days=28), target_date=base_d + timedelta(days=35),
                expected_price=Decimal("9999.00"),
                status="AVAILABLE",
                created_at=datetime(2026, 10, 30, 9, tzinfo=timezone.utc),
            ),
        ]
        db.add_all(rows)
        db.commit()

        # Cutoff = base_d + 24 days (2026-10-25): exactly 3 valid causal samples, error = 100.0 each!
        eval_res = reconcile_and_evaluate_forecasts(
            db, commodity="Banana", district=dist, as_of_date=base_d + timedelta(days=24)
        )
        assert eval_res["status"] == "evaluated"
        assert eval_res["sufficient_evidence"] is True
        assert eval_res["sample_count"] == 3
        assert eval_res["metrics"]["mae"] == 100.0
        assert eval_res["metrics"]["rmse"] == 100.0
        assert eval_res["metrics"]["interval_coverage"] == 100.0

        # Cutoff with only 1 matured prediction (base_d + 10 days) -> must flag insufficient_samples!
        eval_single = reconcile_and_evaluate_forecasts(
            db, commodity="Banana", district=dist, as_of_date=base_d + timedelta(days=10)
        )
        assert eval_single["status"] == "insufficient_samples"
        assert eval_single["sufficient_evidence"] is False
        assert eval_single["sample_count"] == 1

        # HTTP endpoint check
        api_eval = client.get(
            "/api/v1/financial/forecast-evaluation",
            params={"commodity": "Banana", "district": dist, "as_of_date": (base_d + timedelta(days=24)).isoformat()},
        )
        assert api_eval.status_code == 200
        assert api_eval.json()["sample_count"] == 3
    finally:
        db.close()

