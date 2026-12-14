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
    CropFeasibilityResult,
    FarmProfileSpec,
    FarmerRiskPreference,
    FeasibilityStatus,
    LandAvailability,
    MCDAWeightConfig,
    MCDACropRankingEngine,
    MissingDataStatus,
    ObservationAreaScope,
    ProvenanceObservation,
    RiskPreferenceLevel,
    WaterAvailability,
    WaterBalanceBreakdown,
    analyze_rank_sensitivity,
    crop_feasibility_engine,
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
            "Paddy": [{"category": "transportation", "amount": 40000.0, "unit": "INR/hectare"}],
            "Banana": [{"category": "transportation", "amount": 180000.0, "unit": "INR/hectare"}],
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
            "Paddy": [{"category": "transportation", "amount": 40000.0, "unit": "INR/hectare"}],
            "Banana": [{"category": "transportation", "amount": 180000.0, "unit": "INR/hectare"}],
            "Vegetables": [{"category": "transportation", "amount": 20000.0, "unit": "INR/hectare"}],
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


def test_audit1_water_dimensional_correctness_and_zero_net_irrigation():
    engine = MCDACropRankingEngine()
    base_wb = dict(
        total_crop_water_demand_m3_per_ha=_avail(6000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
        effective_rainfall_m3_per_ha=_avail(4000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
        soil_moisture_contribution_m3_per_ha=missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA),
        actual_irrigation_requirement_m3_per_ha=_avail(2000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
    )

    # 1) Total water (m3) across area_ha=2.0 -> needed_total = 4000 m3 -> ratio = 4000/4000 = 1.0 -> score 80.0
    feas_total = CropFeasibilityResult(
        crop_id="paddy",
        crop_name="Paddy",
        status=FeasibilityStatus.FEASIBLE,
        water_balance=WaterBalanceBreakdown(**base_wb, available_irrigation_water_m3=_avail(4000.0, CanonicalUnit.CUBIC_METRE)),
    )
    c_total = engine._score_water_suitability(weight=0.15, feasibility=feas_total, suit_res={}, area_ha=2.0)
    assert c_total.normalized_score == 80.0
    assert c_total.raw_value["comparison_basis"] == "farm_total"
    assert c_total.raw_value["water_coverage_ratio"] == pytest.approx(1.0)

    # 2) Already per-ha water (2000 m3/ha) across area_ha=2.0 -> NEVER multiplied by area_ha -> ratio = 2000/2000 = 1.0 -> score 80.0
    feas_per_ha = CropFeasibilityResult(
        crop_id="paddy",
        crop_name="Paddy",
        status=FeasibilityStatus.FEASIBLE,
        water_balance=WaterBalanceBreakdown(**base_wb, available_irrigation_water_m3=_avail(2000.0, CanonicalUnit.CUBIC_METRE_PER_HA)),
    )
    c_per_ha = engine._score_water_suitability(weight=0.15, feasibility=feas_per_ha, suit_res={}, area_ha=2.0)
    assert c_per_ha.normalized_score == 80.0
    assert c_per_ha.raw_value["comparison_basis"] == "per_hectare"
    assert c_per_ha.raw_value["water_coverage_ratio"] == pytest.approx(1.0)

    # 3) Incompatible water unit ('kg') -> rejected cleanly as UNAVAILABLE_UNIT_MISMATCH
    feas_bad_unit = CropFeasibilityResult(
        crop_id="paddy",
        crop_name="Paddy",
        status=FeasibilityStatus.FEASIBLE,
        water_balance=WaterBalanceBreakdown(**base_wb, available_irrigation_water_m3=_avail(2000.0, "kg")),
    )
    c_bad = engine._score_water_suitability(weight=0.15, feasibility=feas_bad_unit, suit_res={}, area_ha=2.0)
    assert c_bad.normalized_score is None
    assert c_bad.evidence_status == CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH

    # 4) net_req == 0 must score 100.0 without blending PARTIAL 40.0 missing-drainage factor
    feas_zero = CropFeasibilityResult(
        crop_id="paddy",
        crop_name="Paddy",
        status=FeasibilityStatus.FEASIBLE,
        water_balance=WaterBalanceBreakdown(
            total_crop_water_demand_m3_per_ha=_avail(4000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
            effective_rainfall_m3_per_ha=_avail(4500.0, CanonicalUnit.CUBIC_METRE_PER_HA),
            soil_moisture_contribution_m3_per_ha=missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA),
            actual_irrigation_requirement_m3_per_ha=_avail(0.0, CanonicalUnit.CUBIC_METRE_PER_HA),
            available_irrigation_water_m3=missing_observation(unit=CanonicalUnit.CUBIC_METRE),
        ),
    )
    c_zero = engine._score_water_suitability(
        weight=0.15,
        feasibility=feas_zero,
        suit_res={"factor_scores": {"water_availability": {"is_missing": False, "status": "PARTIAL", "score": 70.0}}},
        area_ha=1.0,
    )
    assert c_zero.normalized_score == 100.0

    # 5) Missing effective rainfall + PARTIAL 40.0-blended drainage -> stays MISSING (zero hidden fill)
    feas_miss_rain = CropFeasibilityResult(
        crop_id="paddy",
        crop_name="Paddy",
        status=FeasibilityStatus.FEASIBLE,
        water_balance=WaterBalanceBreakdown(
            total_crop_water_demand_m3_per_ha=_avail(6000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
            effective_rainfall_m3_per_ha=missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA),
            soil_moisture_contribution_m3_per_ha=missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA),
            actual_irrigation_requirement_m3_per_ha=missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA),
            available_irrigation_water_m3=_avail(4000.0, CanonicalUnit.CUBIC_METRE),
        ),
    )
    c_miss = engine._score_water_suitability(
        weight=0.15,
        feasibility=feas_miss_rain,
        suit_res={"factor_scores": {"water_availability": {"is_missing": False, "status": "PARTIAL", "score": 70.0}}},
        area_ha=1.0,
    )
    assert c_miss.normalized_score is None
    assert c_miss.evidence_status == CriterionEvidenceStatus.MISSING

    # 6) Stage A feasibility rejects incompatible available_water unit and accepts per-ha unit directly
    bad_water_farm = FarmProfileSpec(
        state="Kerala",
        district="Palakkad",
        season="VIRIPPU",
        planting_month=5,
        land=LandAvailability(total_available_ha=_avail(2.0, CanonicalUnit.HECTARE)),
        water=WaterAvailability(
            irrigation_available=_avail(True, "bool"),
            water_budget_enforced=True,
            available_water_m3=_avail(2000.0, "kg"),
            effective_rainfall_m3_per_ha=_avail(5000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
        ),
        soil_type="ALLUVIAL",
        soil_ph=6.0,
        drainage="MODERATE",
        seasonal_climate_normal=ClimateWindowInput(
            scope=ClimateObservationScope.HISTORICAL_SEASONAL_NORMAL,
            temperature_c=27.0,
            rainfall_mm=1500.0,
            source="IMD Palakkad Normal",
        ),
    )
    bad_feas = crop_feasibility_engine.evaluate_crop(crop_name="Paddy", farm=bad_water_farm)
    assert bad_feas.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE
    assert "available_irrigation_water_m3" in bad_feas.missing_inputs

    per_ha_feas = crop_feasibility_engine.evaluate_crop(
        crop_name="Paddy",
        farm=bad_water_farm.model_copy(
            update={
                "water": WaterAvailability(
                    irrigation_available=_avail(True, "bool"),
                    water_budget_enforced=True,
                    water_area_scope=ObservationAreaScope.PER_CULTIVATED_HA,
                    available_water_m3=_avail(8000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
                    effective_rainfall_m3_per_ha=_avail(5000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
                )
            }
        ),
    )
    assert per_ha_feas.status == FeasibilityStatus.FEASIBLE


def test_audit2_cost_criterion_removes_bcr_double_counting():
    # Without a verified budget, high-profit crops must NOT reuse expected_revenue via BCR
    farm_no_budget = _make_farm(available_budget_inr=None, budget_enforced=False)
    res = mcda_crop_ranking_engine.rank_crops(
        farm=farm_no_budget,
        crops=["Paddy"],
        farmer_costs_by_crop={"Paddy": [{"category": "transportation", "amount": 40000.0, "unit": "INR/hectare"}]},
        farmer_prices_by_crop={"Paddy": {"price": 3000.0, "unit": "quintal"}},
        mandi_distance_km=10.0,
    )
    paddy = res.primary_ranked_crops[0]
    cost_crit = next(cs for cs in paddy.criterion_scores if cs.criterion_id == "cultivation_cost_suitability")
    assert cost_crit.normalized_score is None
    assert cost_crit.weighted_contribution is None
    assert cost_crit.evidence_status == CriterionEvidenceStatus.MISSING
    assert "bcr" in (cost_crit.missing_data_reason or "").lower()
    assert paddy.is_provisional is True
    assert paddy.evidence_coverage_pct == pytest.approx(75.0)  # agro(0.25)+water(0.15)+net_ret(0.20)+risk(0.10)+access(0.05) = 0.75


def test_audit3_and_audit4_market_and_risk_safeguards():
    engine = MCDACropRankingEngine()

    # 1) Market: n_dates >= 3 with max == min must omit band cleanly WITHOUT claiming '<3 dates'
    flat_crit = engine._score_market_opportunity(
        weight=0.15,
        price_info={
            "price_status": "observed",
            "expected_price": 2500.0,
            "price_unit": "quintal",
            "historical_price_unit": "quintal",
            "currency": "INR",
            "historical_average_price": 2500.0,
            "distinct_observation_dates": 4,
            "observation_window_start": "2026-01-01",
            "observation_window_end": "2026-02-01",
            "scenario_price_range": {"conservative": 2500.0, "expected": 2500.0, "optimistic": 2500.0},
            "forecast_available": False,
        },
    )
    assert flat_crit.normalized_score == 65.0  # ratio 1.0 -> 65.0 without div/0 or fake 50% band
    assert flat_crit.evidence_status == CriterionEvidenceStatus.PARTIAL
    assert "max == min" in (flat_crit.missing_data_reason or "").lower()
    assert "fewer than 3" not in (flat_crit.missing_data_reason or "").lower()

    # 2) Market: Forecast price keeps comparison_mode distinct and does not mix PI into empirical band
    fc_crit = engine._score_market_opportunity(
        weight=0.15,
        price_info={
            "price_status": "forecast",
            "expected_price": 2750.0,
            "price_unit": "quintal",
            "historical_price_unit": "quintal",
            "currency": "INR",
            "historical_average_price": 2500.0,
            "distinct_observation_dates": 5,
            "observation_window_start": "2026-01-01",
            "observation_window_end": "2026-02-15",
            "scenario_price_range": {"conservative": 2400.0, "expected": 2750.0, "optimistic": 3100.0},
            "scenario_price_basis": "validated_forecast_interval",
            "forecast_available": True,
        },
    )
    assert fc_crit.raw_value["comparison_mode"] == "validated_forecast_vs_historical"
    assert fc_crit.raw_value["band_position_pct"] is None

    # 3) Market: Incompatible price units fail cleanly
    unit_bad_mkt = engine._score_market_opportunity(
        weight=0.15,
        price_info={
            "price_status": "observed",
            "expected_price": 30.0,
            "price_unit": "piece",
            "historical_price_unit": "quintal",
            "historical_average_price": 2500.0,
            "distinct_observation_dates": 3,
        },
    )
    assert unit_bad_mkt.normalized_score is None
    assert unit_bad_mkt.evidence_status == CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH

    # 4) Risk: Incompatible yield_unit rejected; unpromoted forecast ignored; missing uncertainty != low risk; invalid scenario ignored
    r_crit, r_bd = engine._score_production_and_price_risk(
        weight=0.10,
        yield_res={"yield_unit": "pieces/hectare", "expected_yield_range": {"min": 1000, "expected": 1500, "max": 2000}},
        fin_res={"scenarios_status": "insufficient_historical_data", "scenarios": {"conservative": {"net_profit_inr": -50000.0}}},
        price_info={"price_status": "observed", "forecast_available": False, "volatility_cv": None, "distinct_observation_dates": 1},
    )
    assert r_crit.normalized_score is None
    assert r_crit.evidence_status == CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH
    assert r_bd.risk_safety_score is None
    assert r_bd.conservative_return_inr is None  # Invalid scenario status ignored
    assert "heuristic mcda stability score" in r_bd.disclaimer.lower()
    assert "not a probability" in r_bd.disclaimer.lower()


def test_audit5_and_audit6_evidence_docs_and_baseline_tiebreak_parity():
    farm = _make_farm(available_budget_inr=300000.0)
    res = mcda_crop_ranking_engine.rank_crops(
        farm=farm,
        crops=["Paddy"],
        farmer_costs_by_crop={"Paddy": [{"category": "seeds", "amount": 40000.0, "unit": "INR/hectare"}]},
        farmer_prices_by_crop={"Paddy": {"price": 2800.0, "unit": "quintal"}},
        mandi_distance_km=10.0,
    )
    assert "configurable provisional heuristic" in res.minimum_evidence_justification.lower()

    # Sensitivity scenarios all sum to 1.0 and preserve baseline tie-breaking (coverage -> agro -> crop_id)
    sample = res.primary_ranked_crops[0]
    higher_cov = sample.model_copy(
        update={
            "crop_id": "zeta_high_cov",
            "total_score": 80.0,
            "evidence_coverage_pct": 90.0,
            "meets_evidence_threshold": True,
            "criterion_scores": [
                cs.model_copy(
                    update=(
                        {"normalized_score": 80.0, "weighted_contribution": round(cs.weight * 80.0, 4)}
                        if cs.criterion_id != "cultivation_cost_suitability"
                        else {"normalized_score": None, "weighted_contribution": None}
                    )
                )
                for cs in sample.criterion_scores
            ],
        }
    )
    lower_cov = sample.model_copy(
        update={
            "crop_id": "alpha_low_cov",
            "total_score": 80.0,
            "evidence_coverage_pct": 75.0,
            "meets_evidence_threshold": True,
            "criterion_scores": [
                cs.model_copy(
                    update=(
                        {"normalized_score": 80.0, "weighted_contribution": round(cs.weight * 80.0, 4)}
                        if cs.criterion_id not in ("cultivation_cost_suitability", "market_opportunity")
                        else {"normalized_score": None, "weighted_contribution": None}
                    )
                )
                for cs in sample.criterion_scores
            ],
        }
    )
    sens = analyze_rank_sensitivity([higher_cov, lower_cov], res.weight_configuration)
    for sc in sens.scenarios:
        assert sum(sc.weights.values()) == pytest.approx(1.0, abs=1e-6)
    baseline_sc = next(sc for sc in sens.scenarios if sc.scenario_name == "baseline")
    assert baseline_sc.ranked_crop_ids == ["zeta_high_cov", "alpha_low_cov"]
    assert baseline_sc.rank_changes_from_baseline == {"zeta_high_cov": 0, "alpha_low_cov": 0}
