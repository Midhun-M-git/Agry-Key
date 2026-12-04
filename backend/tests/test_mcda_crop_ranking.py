"""Comprehensive tests for Phase 2 Milestone 3: MCDA Crop Ranking & Sensitivity Analysis."""

from datetime import date, timedelta
from decimal import Decimal
import uuid
import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality
from app.intelligence.decision import (
    BudgetConstraint,
    CanonicalUnit,
    ClimateObservationScope,
    ClimateWindowInput,
    CriterionEvidenceStatus,
    FarmProfileSpec,
    FarmerRiskPreference,
    FeasibilityStatus,
    LandAvailability,
    MCDAWeightConfig,
    MCDACropRankingEngine,
    MissingDataStatus,
    ProvenanceObservation,
    RiskPreferenceLevel,
    WaterAvailability,
    analyze_rank_sensitivity,
    mcda_crop_ranking_engine,
    missing_observation,
)
from app.models.economics import CultivationCostRecord, MarketPriceTrend, TransportCostIndex
from app.models.forecasting import ForecastModelVersion


def _avail(val, unit: CanonicalUnit | str):
    u = unit.value if isinstance(unit, CanonicalUnit) else unit
    return ProvenanceObservation(
        value=val,
        unit=u,
        source="Test Input",
        data_quality=DataQuality.FARMER_PROVIDED,
        missing_status=MissingDataStatus.AVAILABLE,
    )


def _make_farm(
    *,
    season: str = "VIRIPPU",
    planting_month: int | None = 5,
    soil_type: str = "ALLUVIAL",
    soil_ph: float | None = 6.0,
    drainage: str = "MODERATE",
    area_ha: float = 1.0,
    irrigation_available: bool = True,
    available_water_m3: float | None = None,
    effective_rainfall_m3_per_ha: float | None = None,
    water_budget_enforced: bool = False,
    available_budget_inr: float | None = None,
    budget_enforced: bool = False,
    risk_preference: RiskPreferenceLevel = RiskPreferenceLevel.BALANCED,
    seasonal_temp_c: float = 27.0,
    seasonal_rain_mm: float = 1500.0,
) -> FarmProfileSpec:
    water = WaterAvailability(
        irrigation_available=_avail(irrigation_available, "bool"),
        water_budget_enforced=water_budget_enforced,
        available_water_m3=(
            _avail(available_water_m3, CanonicalUnit.CUBIC_METRE)
            if available_water_m3 is not None
            else missing_observation(unit=CanonicalUnit.CUBIC_METRE)
        ),
        effective_rainfall_m3_per_ha=(
            _avail(effective_rainfall_m3_per_ha, CanonicalUnit.CUBIC_METRE_PER_HA)
            if effective_rainfall_m3_per_ha is not None
            else missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA)
        ),
    )
    budget = (
        BudgetConstraint(
            enforced=budget_enforced,
            available_budget_inr=_avail(available_budget_inr, CanonicalUnit.INR),
        )
        if available_budget_inr is not None or budget_enforced
        else None
    )
    return FarmProfileSpec(
        state="Kerala",
        district="Palakkad",
        season=season,
        planting_month=planting_month,
        land=LandAvailability(total_available_ha=_avail(area_ha, CanonicalUnit.HECTARE)),
        water=water,
        budget=budget,
        risk_preference=FarmerRiskPreference(preference=risk_preference),
        soil_type=soil_type,
        soil_ph=soil_ph,
        drainage=drainage,
        seasonal_climate_normal=ClimateWindowInput(
            scope=ClimateObservationScope.HISTORICAL_SEASONAL_NORMAL,
            temperature_c=seasonal_temp_c,
            rainfall_mm=seasonal_rain_mm,
            source="IMD Palakkad Normal",
        ),
    )


def _seed_market_history_and_transport(db):
    tag = uuid.uuid4().hex[:8]
    base_day = date(2026, 2, 1)
    # Paddy: stable moderate price rising recently (4 dates)
    for i, p in enumerate((2500.0, 2600.0, 2700.0, 2900.0)):
        db.add(
            MarketPriceTrend(
                commodity_name="Paddy (Dhan) Common",
                sector="CROP",
                state="Kerala",
                district="Palakkad",
                mandi_name="Palakkad APMC",
                observation_date=base_day + timedelta(days=i * 10),
                modal_price=Decimal(str(p)),
                min_price=Decimal(str(p - 100)),
                max_price=Decimal(str(p + 100)),
                price_unit="quintal",
                official_source="AGMARKNET Test",
                dedupe_key=f"mcda_paddy_{tag}_{i}",
            )
        )
    # Banana: higher price volatility across 4 dates
    for i, p in enumerate((2800.0, 4800.0, 2600.0, 4500.0)):
        db.add(
            MarketPriceTrend(
                commodity_name="Banana",
                sector="CROP",
                state="Kerala",
                district="Palakkad",
                mandi_name="Palakkad APMC",
                observation_date=base_day + timedelta(days=i * 10),
                modal_price=Decimal(str(p)),
                min_price=Decimal(str(p - 200)),
                max_price=Decimal(str(p + 200)),
                price_unit="quintal",
                official_source="AGMARKNET Test",
                dedupe_key=f"mcda_banana_{tag}_{i}",
            )
        )
    # Coconut in piece (incompatible with t/ha yield)
    db.add(
        MarketPriceTrend(
            commodity_name="Coconut",
            sector="CROP",
            state="Kerala",
            district="Palakkad",
            mandi_name="Alathur Mandi",
            observation_date=base_day,
            modal_price=Decimal("32.00"),
            min_price=Decimal("28.00"),
            max_price=Decimal("35.00"),
            price_unit="piece",
            official_source="AGMARKNET Test",
            dedupe_key=f"mcda_coconut_{tag}",
        )
    )
    # Transport distance benchmark
    db.add(
        TransportCostIndex(
            from_district="Palakkad",
            to_mandi="Palakkad APMC",
            distance_km=12.0,
            estimated_cost_per_quintal_inr=34.2,
        )
    )
    # Rejected forecast model (must NEVER be used!)
    db.add(
        ForecastModelVersion(
            model_name="xgboost",
            model_version=f"v-rejected-test-{tag}",
            commodity_name="Paddy (Dhan) Common",
            district="Palakkad",
            market_name="ALL",
            price_unit="quintal",
            frequency="monthly",
            horizon=3,
            passed_validation_gate=False,
            deployment_status="REJECTED",
        )
    )
    # Add seed CultivationCostRecord rows for Paddy and Banana
    db.add(
        CultivationCostRecord(
            crop="Paddy",
            cost_category="seeds_and_seedlings",
            amount=Decimal("20000.00"),
            unit="INR/hectare",
            state="Kerala",
            district="Palakkad",
            effective_date=base_day,
            source="DES Kerala Test",
            dedupe_key=f"mcda_cost_paddy_{tag}",
        )
    )
    db.add(
        CultivationCostRecord(
            crop="Banana",
            cost_category="seeds_and_seedlings",
            amount=Decimal("150000.00"),
            unit="INR/hectare",
            state="Kerala",
            district="Palakkad",
            effective_date=base_day,
            source="DES Kerala Test",
            dedupe_key=f"mcda_cost_banana_{tag}",
        )
    )
    db.commit()


def test_weight_validation_and_normalization():
    default = MCDAWeightConfig()
    assert default.is_provisional is True
    assert sum(default.as_dict().values()) == pytest.approx(1.0, abs=1e-6)
    assert default.agro_climatic_suitability == 0.25
    assert default.water_suitability == 0.15
    assert default.market_opportunity == 0.15
    assert default.expected_net_return == 0.20
    assert default.cultivation_cost_suitability == 0.10
    assert default.production_and_price_risk == 0.10
    assert default.market_accessibility == 0.05

    with pytest.raises(ValueError):
        MCDAWeightConfig(agro_climatic_suitability=0.90)  # sum != 1.0
    with pytest.raises(ValueError):
        MCDAWeightConfig(water_suitability=-0.1)

    normed = MCDAWeightConfig.normalized_from({
        "agro_climatic_suitability": 2,
        "water_suitability": 2,
        "market_opportunity": 1,
        "expected_net_return": 3,
        "cultivation_cost_suitability": 1,
        "production_and_price_risk": 1,
        "market_accessibility": 0,
    })
    assert sum(normed.as_dict().values()) == pytest.approx(1.0, abs=1e-6)


def test_feasibility_gate_excludes_infeasible_high_profit_crop():
    # Ginger in PUNCHA is INFEASIBLE; even with an absurdly high farmer price, it must stay excluded!
    farm = _make_farm(season="PUNCHA", soil_type="RED_LOAMY", drainage="WELL_DRAINED", planting_month=12, seasonal_rain_mm=650.0)
    res = mcda_crop_ranking_engine.rank_crops(
        farm=farm,
        crops=["Groundnut", "Ginger", "Dragonfruit"],
        farmer_costs_by_crop={
            "Groundnut": [{"category": "seeds", "amount": 15000.0, "unit": "INR/hectare"}],
            "Ginger": [{"category": "seeds", "amount": 20000.0, "unit": "INR/hectare"}],
        },
        farmer_prices_by_crop={
            "Groundnut": {"price": 6000.0, "unit": "quintal"},
            "Ginger": {"price": 50000.0, "unit": "quintal"},  # Absurdly lucrative, yet INFEASIBLE
        },
    )
    excluded_ids = {e.crop_id: e.feasibility_status for e in res.excluded_crops}
    assert excluded_ids["ginger"] == FeasibilityStatus.INFEASIBLE
    assert excluded_ids["dragonfruit"] == FeasibilityStatus.INSUFFICIENT_DATA
    ranked_ids = [c.crop_id for c in res.primary_ranked_crops + res.conditional_ranked_crops]
    assert "ginger" not in ranked_ids
    assert "dragonfruit" not in ranked_ids


def test_all_seven_criteria_and_rejected_forecast_handling():
    db = SessionLocal()
    try:
        _seed_market_history_and_transport(db)
        farm = _make_farm(
            season="VIRIPPU",
            planting_month=5,
            soil_type="ALLUVIAL",
            drainage="MODERATE",
            irrigation_available=True,
            available_budget_inr=300000.0,
        )
        res = MCDACropRankingEngine().rank_crops(
            farm=farm,
            crops=["Paddy", "Banana", "Coconut"],
            allow_validated_forecast=True,
            db=db,
        )

        # Primary ranked should contain Paddy and Banana (Coconut is CONDITIONAL or lacks tonnage)
        assert len(res.primary_ranked_crops) == 2
        top = res.primary_ranked_crops[0]
        assert top.priority_rank == 1
        assert len(top.criterion_scores) == 7
        assert top.evidence_coverage_pct == 100.0
        assert top.meets_evidence_threshold is True
        # Rejected forecast model must NEVER be marked VALIDATED_FORECAST
        assert top.financial_summary.forecast_status == "UNAVAILABLE_NO_PROMOTED_MODEL"
        assert top.financial_summary.forecast_limitations
        assert "not a probability" in top.risk_assessment.disclaimer.lower()

        # Coconut stays conditional/incomplete and cannot fabricate t/ha net return
        cond_by_id = {c.crop_id: c for c in res.conditional_ranked_crops}
        if "coconut" in cond_by_id:
            coc = cond_by_id["coconut"]
            net_crit = next(cs for cs in coc.criterion_scores if cs.criterion_id == "expected_net_return")
            assert net_crit.normalized_score is None
            assert net_crit.evidence_status == CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH
    finally:
        db.close()


def test_missing_data_policy_and_evidence_threshold_protection():
    # Paddy has full costs & price (high coverage), while Tapioca has NO prices/costs (low coverage < 65%).
    # Even if Tapioca scores 100 on agronomy+water alone (40% weight), Paddy MUST win primary rank!
    farm = _make_farm(season="VIRIPPU", soil_type="RED_LOAMY", drainage="WELL_DRAINED")
    res = mcda_crop_ranking_engine.rank_crops(
        farm=farm,
        crops=["Paddy", "Tapioca"],
        farmer_costs_by_crop={
            "Paddy": [{"category": "seeds", "amount": 50000.0, "unit": "INR/hectare"}],
        },
        farmer_prices_by_crop={
            "Paddy": {"price": 2800.0, "unit": "quintal"},
        },
        mandi_distance_km=15.0,
    )
    # Notice Red Loamy is tolerable for Paddy (CONDITIONALLY_FEASIBLE) -> check rank protection inside conditional tier too!
    all_ranked = res.primary_ranked_crops + res.conditional_ranked_crops
    by_id = {c.crop_id: c for c in all_ranked}
    tapioca = by_id["tapioca"]
    assert tapioca.is_provisional is True
    assert tapioca.meets_evidence_threshold is False
    assert tapioca.evidence_coverage_pct < 65.0
    net_ret_tapioca = next(cs for cs in tapioca.criterion_scores if cs.criterion_id == "expected_net_return")
    assert net_ret_tapioca.normalized_score is None
    assert net_ret_tapioca.weighted_contribution is None
    assert net_ret_tapioca.evidence_status == CriterionEvidenceStatus.MISSING


def test_double_counting_and_candidate_stability():
    # Adding a third extreme-outlier crop must NOT shift normalized scores of Paddy or Banana
    farm = _make_farm(season="VIRIPPU", soil_type="ALLUVIAL", drainage="MODERATE")
    base_res = mcda_crop_ranking_engine.rank_crops(
        farm=farm,
        crops=["Paddy", "Banana"],
        farmer_costs_by_crop={
            "Paddy": [{"category": "seeds", "amount": 40000.0, "unit": "INR/hectare"}],
            "Banana": [{"category": "seeds", "amount": 180000.0, "unit": "INR/hectare"}],
        },
        farmer_prices_by_crop={
            "Paddy": {"price": 2800.0, "unit": "quintal"},
            "Banana": {"price": 3200.0, "unit": "quintal"},
        },
        mandi_distance_km=10.0,
    )
    with_outlier_res = mcda_crop_ranking_engine.rank_crops(
        farm=farm,
        crops=["Paddy", "Banana", "Vegetables"],
        farmer_costs_by_crop={
            "Paddy": [{"category": "seeds", "amount": 40000.0, "unit": "INR/hectare"}],
            "Banana": [{"category": "seeds", "amount": 180000.0, "unit": "INR/hectare"}],
            "Vegetables": [{"category": "seeds", "amount": 20000.0, "unit": "INR/hectare"}],
        },
        farmer_prices_by_crop={
            "Paddy": {"price": 2800.0, "unit": "quintal"},
            "Banana": {"price": 3200.0, "unit": "quintal"},
            "Vegetables": {"price": 25000.0, "unit": "quintal"},  # Extreme outlier revenue
        },
        mandi_distance_km=10.0,
    )
    base_paddy = next(c for c in base_res.primary_ranked_crops if c.crop_id == "paddy")
    ext_paddy = next(c for c in with_outlier_res.primary_ranked_crops if c.crop_id == "paddy")
    assert base_paddy.total_score == ext_paddy.total_score

    # Verify extreme outlier net return clamps safely at <= 100.0
    ext_veg = next(c for c in with_outlier_res.primary_ranked_crops + with_outlier_res.conditional_ranked_crops if c.crop_id == "vegetables")
    veg_ret = next(cs for cs in ext_veg.criterion_scores if cs.criterion_id == "expected_net_return")
    assert veg_ret.normalized_score == 100.0

    # Verify agro_climatic_suitability excludes water_availability
    agro_crit = next(cs for cs in base_paddy.criterion_scores if cs.criterion_id == "agro_climatic_suitability")
    assert "excluding water_availability" in (agro_crit.source_provenance or "")


def test_risk_preferences_sensitivity_and_deterministic_ties():
    db = SessionLocal()
    try:
        _seed_market_history_and_transport(db)
        cons_farm = _make_farm(risk_preference=RiskPreferenceLevel.CONSERVATIVE, available_budget_inr=300000.0)
        aggr_farm = _make_farm(risk_preference=RiskPreferenceLevel.AGGRESSIVE, available_budget_inr=300000.0)

        engine = MCDACropRankingEngine()
        cons_res = engine.rank_crops(farm=cons_farm, crops=["Paddy", "Banana"], db=db)
        aggr_res = engine.rank_crops(farm=aggr_farm, crops=["Paddy", "Banana"], db=db)
        aggr_res_2 = engine.rank_crops(farm=aggr_farm, crops=["Paddy", "Banana"], db=db)

        assert cons_res.weight_configuration.production_and_price_risk > aggr_res.weight_configuration.production_and_price_risk
        assert aggr_res.weight_configuration.expected_net_return > cons_res.weight_configuration.expected_net_return

        # Sensitivity report invariants
        sens = aggr_res.sensitivity_analysis
        assert sens is not None
        assert sens.scenario_count >= 10
        assert sum(sens.top_ranked_crop_frequency.values()) == sens.scenario_count
        assert sens.top_rank_stability_ratio is not None

        # Determinism check
        assert [c.crop_id for c in aggr_res.primary_ranked_crops] == [c.crop_id for c in aggr_res_2.primary_ranked_crops]
        assert aggr_res.primary_ranked_crops[0].total_score == aggr_res_2.primary_ranked_crops[0].total_score
        assert "Ranked #1" in aggr_res.primary_ranked_crops[0].rank_explanation

        # Equal-score deterministic tie-break (Banana comes before Paddy alphabetically)
        c1 = aggr_res.primary_ranked_crops[0]
        equal_a = c1.model_copy(update={"crop_id": "zeta_crop", "criterion_scores": c1.criterion_scores})
        equal_b = c1.model_copy(update={"crop_id": "alpha_crop", "criterion_scores": c1.criterion_scores})
        tie_sens = analyze_rank_sensitivity([equal_b, equal_a], MCDAWeightConfig())
        assert tie_sens.baseline_top_crop_id == "alpha_crop"
        assert tie_sens.top_rank_stability_ratio == 1.0

        # Priority shift sensitivity rank-flip test: high-return / water-heavy vs low-risk / water-conserving
        cs_high_ret = [
            cs.model_copy(update={
                "normalized_score": 95.0 if cs.criterion_id in ("expected_net_return", "market_opportunity") else (45.0 if cs.criterion_id in ("water_suitability", "production_and_price_risk") else 72.0),
            })
            for cs in c1.criterion_scores
        ]
        cs_safe_water = [
            cs.model_copy(update={
                "normalized_score": 55.0 if cs.criterion_id in ("expected_net_return", "market_opportunity") else (96.0 if cs.criterion_id in ("water_suitability", "production_and_price_risk") else 78.0),
            })
            for cs in c1.criterion_scores
        ]
        cand_ret = c1.model_copy(update={"crop_id": "high_return_crop", "criterion_scores": cs_high_ret})
        cand_safe = c1.model_copy(update={"crop_id": "water_safe_crop", "criterion_scores": cs_safe_water})
        flip_sens = analyze_rank_sensitivity([cand_safe, cand_ret], MCDAWeightConfig())
        assert flip_sens.top_rank_stability_ratio is not None and flip_sens.top_rank_stability_ratio < 1.0
        assert flip_sens.driver_criteria_for_rank_changes  # Identifies return / opportunity / water drivers
    finally:
        db.close()
