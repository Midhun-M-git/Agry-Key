"""Acceptance tests for Task 4: CACP Cost Basis (A2 / A2+FL / C2) & Optional Category Provenance."""

from datetime import date
from decimal import Decimal
import uuid

import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality, ValidationStatus
from app.models.economics import MarketPriceTrend
from app.services.cultivation_cost_service import (
    ALL_COST_CATEGORIES,
    A2_COST_CATEGORIES,
    COST_CATEGORIES,
    COST_CATEGORY_LABELS,
    OPTIONAL_COST_CATEGORIES,
    build_default_optional_cost_observations,
    cultivation_cost_service,
)
from app.services.financial_decision_service import financial_decision_service
from app.services.profit_intelligence_service import ProfitIntelligenceService


def _seed_market_price(db, *, commodity: str, district: str, price: float = 2400.0):
    uid = uuid.uuid4().hex[:8]
    db.add(
        MarketPriceTrend(
            commodity_name=commodity,
            sector="CROP",
            state="Kerala",
            district=district,
            mandi_name=f"{district} APMC",
            variety="Common",
            grade="FAQ",
            modal_price=Decimal(str(price)),
            min_price=Decimal(str(price * 0.9)),
            max_price=Decimal(str(price * 1.1)),
            price_unit="quintal",
            arrival_date=date.today(),
            observation_date=date.today(),
            official_source="Test Agmarknet",
            source_id=f"test-{uid}",
            data_quality=DataQuality.HISTORICAL.value,
            validation_status=ValidationStatus.VALID.value,
            is_live=False,
            dedupe_key=f"cb-{uid}",
        )
    )
    db.commit()


def test_optional_categories_default_to_not_provided_and_never_fabricated():
    defaults = build_default_optional_cost_observations()
    assert set(defaults.keys()) == {
        "family_labour_imputed",
        "land_rent_opportunity",
        "interest_on_working_capital",
        "crop_insurance",
    }
    for cat, obs in defaults.items():
        assert obs.value is None
        assert obs.missing_status.value == "NOT_PROVIDED"
        assert cat in COST_CATEGORY_LABELS
        assert cat in ALL_COST_CATEGORIES

    res = cultivation_cost_service.estimate_cost(
        crop_name="Paddy",
        state="Kerala",
        district="Palakkad",
        area_acres=1.0,
        farmer_costs=[{"category": c, "amount": 2000.0, "unit": "INR/acre"} for c in COST_CATEGORIES],
    )
    assert res["cost_basis"] == "A2"
    assert res["completeness_status"] == "complete"
    for cat in OPTIONAL_COST_CATEGORIES:
        obs_out = res["optional_cost_observations"][cat]
        assert obs_out["value"] is None
        assert obs_out["missing_status"] == "NOT_PROVIDED"


def test_cost_basis_monotonicity_a2_le_a2fl_le_c2():
    a2_inputs = [{"category": c, "amount": 1000.0, "unit": "INR/acre"} for c in A2_COST_CATEGORIES]
    res_only_a2 = cultivation_cost_service.estimate_cost(
        crop_name="Paddy",
        area_acres=2.0,
        farmer_costs=a2_inputs,
        cost_basis="C2",
    )
    totals_no_ext = res_only_a2["cost_basis_totals"]
    assert totals_no_ext["A2+FL"]["total_investment_inr"] >= totals_no_ext["A2"]["total_investment_inr"]
    assert totals_no_ext["C2"]["total_investment_inr"] >= totals_no_ext["A2+FL"]["total_investment_inr"]
    assert totals_no_ext["C2"]["total_investment_inr"] == totals_no_ext["A2"]["total_investment_inr"]

    extended_inputs = a2_inputs + [
        {"category": "family_labour_imputed", "amount": 4500.0, "unit": "INR/acre"},
        {"category": "land_rent_opportunity", "amount": 6000.0, "unit": "INR/acre"},
        {"category": "interest_on_working_capital", "amount": 1200.0, "unit": "INR/acre"},
        {"category": "crop_insurance", "amount": 500.0, "unit": "INR/acre"},
    ]
    res_a2 = cultivation_cost_service.estimate_cost(
        crop_name="Paddy", area_acres=2.0, farmer_costs=extended_inputs, cost_basis="A2"
    )
    res_fl = cultivation_cost_service.estimate_cost(
        crop_name="Paddy", area_acres=2.0, farmer_costs=extended_inputs, cost_basis="A2+FL"
    )
    res_c2 = cultivation_cost_service.estimate_cost(
        crop_name="Paddy", area_acres=2.0, farmer_costs=extended_inputs, cost_basis="C2"
    )
    assert res_a2["cost_basis"] == "A2"
    assert res_fl["cost_basis"] == "A2+FL"
    assert res_c2["cost_basis"] == "C2"
    assert res_fl["total_investment_inr"] > res_a2["total_investment_inr"]
    assert res_c2["total_investment_inr"] > res_fl["total_investment_inr"]


def test_financial_projection_defaults_to_a2_and_flags_partial_when_a2fl_lacks_family_labour():
    db = SessionLocal()
    try:
        dist = f"CostBasis-{uuid.uuid4().hex[:6]}"
        _seed_market_price(db, commodity="Paddy", district=dist, price=2800.0)
        a2_costs = [{"category": c, "amount": 2500.0, "unit": "INR/acre"} for c in COST_CATEGORIES]

        common = dict(
            crop_name="Paddy",
            state="Kerala",
            district=dist,
            area_acres=1.0,
            season="VIRIPPU",
            soil_type="ALLUVIAL",
            soil_ph=6.0,
            nitrogen_kg_ha=300.0,
            phosphorus_kg_ha=25.0,
            potassium_kg_ha=150.0,
            organic_carbon_pct=0.9,
            drainage="MODERATE",
            irrigation_available=True,
            rainfall_mm=1500.0,
            temperature_c=27.0,
            humidity_pct=78.0,
            marketable_yield_pct=92.0,
            farmer_costs=a2_costs,
            db=db,
        )

        # Default projection without family_labour_imputed reports cost_basis="A2" (never silently A2+FL)
        proj_default = financial_decision_service.evaluate_crop_financials(**common)
        assert proj_default["cost_basis"] == "A2"
        assert proj_default["completeness_status"] == "complete"
        assert proj_default["optional_cost_observations"]["family_labour_imputed"]["value"] is None
        assert proj_default["optional_cost_observations"]["family_labour_imputed"]["missing_status"] == "NOT_PROVIDED"

        # Requesting A2+FL without family_labour_imputed must mark completeness_status="partial"
        proj_a2fl_missing = financial_decision_service.evaluate_crop_financials(
            cost_basis="A2+FL",
            **common,
        )
        assert proj_a2fl_missing["cost_basis"] == "A2+FL"
        assert proj_a2fl_missing["completeness_status"] == "partial"
        assert proj_a2fl_missing["cost_coverage_status"] == "PARTIAL_COSTS"
        assert "family_labour_imputed" in proj_a2fl_missing["cost_coverage"]["unknown_categories"]

        # Supplying family_labour_imputed resolves A2+FL cleanly
        proj_a2fl_full = financial_decision_service.evaluate_crop_financials(
            cost_basis="A2+FL",
            **{
                **common,
                "farmer_costs": a2_costs + [{"category": "family_labour_imputed", "amount": 5000.0, "unit": "INR/acre"}],
            },
        )
        assert proj_a2fl_full["cost_basis"] == "A2+FL"
        assert proj_a2fl_full["completeness_status"] == "complete"
        assert proj_a2fl_full["total_costs_inr"] > proj_default["total_costs_inr"]

        # ProfitIntelligenceService surfaces cost_basis on recommendation entries
        recs = ProfitIntelligenceService._build_recommendations(
            [proj_default], [], budget_inr=None, risk_tolerance="MODERATE"
        )
        assert recs["best_expected_profit"]["cost_basis"] == "A2"
    finally:
        db.close()
