"""Comprehensive tests for Phase 2 Milestone 4: LP/MILP Farm Land Allocation Engine."""

from datetime import date, timedelta
from decimal import Decimal
import uuid
import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality
from app.intelligence.decision import (
    ALLOCATION_ENGINE_VERSION,
    BudgetConstraint,
    CandidateOptSpec,
    CanonicalUnit,
    ClimateObservationScope,
    ClimateWindowInput,
    CropAreaBound,
    CropFeasibilityResult,
    CropRankingResponse,
    FarmAllocationEngine,
    FarmProfileSpec,
    FarmerRiskPreference,
    FeasibilityStatus,
    FinancialSummarySnapshot,
    LandAvailability,
    LowLevelSolveResult,
    MCDAWeightConfig,
    MissingDataStatus,
    ObservationAreaScope,
    ProvenanceObservation,
    RankedCropRecommendation,
    ResourceLimitSpec,
    RiskAssessmentBreakdown,
    RiskPreferenceLevel,
    SolverMethod,
    SolverStatus,
    WaterAvailability,
    WaterBalanceBreakdown,
    crop_feasibility_engine,
    farm_allocation_engine,
    mcda_crop_ranking_engine,
    missing_observation,
    solve_linear_farm_allocation,
    validate_allocation_solution,
)
from app.intelligence.decision.allocation import _map_highs_status
from app.models.economics import CultivationCostRecord, MarketPriceTrend


def _avail(val, unit: CanonicalUnit | str):
    u = unit.value if isinstance(unit, CanonicalUnit) else unit
    return ProvenanceObservation(
        value=val,
        unit=u,
        source="Allocation Test Input",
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
    area_val: float = 2.0,
    area_unit: str = "ha",
    irrigation_available: bool = True,
    available_water_val: float | None = None,
    available_water_unit: str = "m3",
    water_area_scope: ObservationAreaScope = ObservationAreaScope.UNSPECIFIED,
    effective_rainfall_m3_per_ha: float | None = None,
    water_budget_enforced: bool = False,
    available_budget_val: float | None = None,
    available_budget_unit: str = "INR",
    budget_area_scope: ObservationAreaScope = ObservationAreaScope.UNSPECIFIED,
    budget_enforced: bool = False,
    farmer_min_viable_area_ha: float | None = None,
    seasonal_temp_c: float = 27.0,
    seasonal_rain_mm: float = 1500.0,
) -> FarmProfileSpec:
    water = WaterAvailability(
        irrigation_available=_avail(irrigation_available, "bool"),
        water_budget_enforced=water_budget_enforced,
        water_area_scope=water_area_scope,
        available_water_m3=(
            _avail(available_water_val, available_water_unit)
            if available_water_val is not None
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
            budget_area_scope=budget_area_scope,
            available_budget_inr=(
                _avail(available_budget_val, available_budget_unit)
                if available_budget_val is not None
                else missing_observation(unit=CanonicalUnit.INR)
            ),
        )
        if available_budget_val is not None or budget_enforced
        else None
    )
    return FarmProfileSpec(
        state="Kerala",
        district="Palakkad",
        season=season,
        planting_month=planting_month,
        land=LandAvailability(
            total_available_ha=_avail(area_val, area_unit),
            farmer_min_viable_area_ha=farmer_min_viable_area_ha,
        ),
        water=water,
        budget=budget,
        risk_preference=FarmerRiskPreference(preference=RiskPreferenceLevel.BALANCED),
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


def _synthetic_ranking(
    *,
    farm: FarmProfileSpec,
    crops_spec: list[dict],
) -> CropRankingResponse:
    """Builds deterministic M3 response with known analytical financial & water values."""
    prim: list[RankedCropRecommendation] = []
    cond: list[RankedCropRecommendation] = []
    farm_ha = farm.land.total_available_ha.value or 1.0

    for idx, spec in enumerate(crops_spec, start=1):
        status = spec.get("feasibility_status", FeasibilityStatus.FEASIBLE)
        net_irrig = spec.get("net_irrig_m3_per_ha")
        wb = WaterBalanceBreakdown(
            total_crop_water_demand_m3_per_ha=_avail(6000.0, CanonicalUnit.CUBIC_METRE_PER_HA),
            effective_rainfall_m3_per_ha=(
                _avail(4000.0, CanonicalUnit.CUBIC_METRE_PER_HA)
                if net_irrig is not None
                else missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA)
            ),
            soil_moisture_contribution_m3_per_ha=missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA),
            actual_irrigation_requirement_m3_per_ha=(
                _avail(net_irrig, CanonicalUnit.CUBIC_METRE_PER_HA)
                if net_irrig is not None
                else missing_observation(unit=CanonicalUnit.CUBIC_METRE_PER_HA)
            ),
            available_irrigation_water_m3=farm.water.available_water_m3,
        )
        feas = CropFeasibilityResult(
            crop_id=spec["crop_id"],
            crop_name=spec["crop_name"],
            status=status,
            reasons=spec.get("reasons", []),
            missing_inputs=spec.get("missing_inputs", []),
            feasible_max_area_ha=spec.get("feasible_max_area_ha"),
            water_balance=wb,
        )
        ret_ha = spec.get("net_return_per_ha")
        cost_ha = spec.get("cost_per_ha")
        cons_ha = spec.get("conservative_per_ha")
        opt_ha = spec.get("optimistic_per_ha")
        fin_snap = FinancialSummarySnapshot(
            financial_status=spec.get("financial_status", "complete"),
            total_costs_inr=(cost_ha * farm_ha) if cost_ha is not None else None,
            cost_per_ha_inr=cost_ha,
            expected_net_return_inr=(ret_ha * farm_ha) if ret_ha is not None else None,
            expected_net_return_per_ha_inr=ret_ha,
            conservative_return_inr=(cons_ha * farm_ha) if cons_ha is not None else None,
            optimistic_return_inr=(opt_ha * farm_ha) if opt_ha is not None else None,
            forecast_status="UNAVAILABLE_NO_PROMOTED_MODEL",
        )
        rec = RankedCropRecommendation(
            crop_id=spec["crop_id"],
            crop_name=spec["crop_name"],
            canonical_market_name=spec["crop_name"],
            feasibility_status=status,
            recommendation_tier="PRIMARY_RANKED" if status == FeasibilityStatus.FEASIBLE else "CONDITIONAL_RANKED",
            priority_rank=idx,
            total_score=spec.get("mcda_score", 75.0),
            observed_weighted_sum=spec.get("mcda_score", 75.0),
            evidence_coverage_pct=90.0,
            meets_evidence_threshold=True,
            is_provisional=False,
            evidence_quality="HIGH",
            criterion_scores=[],
            financial_summary=fin_snap,
            risk_assessment=RiskAssessmentBreakdown(),
            feasibility=feas,
            rank_explanation="Synthetic test fixture",
        )
        if status == FeasibilityStatus.FEASIBLE:
            prim.append(rec)
        else:
            cond.append(rec)

    return CropRankingResponse(
        weight_configuration=MCDAWeightConfig(),
        farm_context={"state": "Kerala", "district": "Palakkad", "area_ha": farm_ha},
        primary_ranked_crops=prim,
        conditional_ranked_crops=cond,
        excluded_crops=[],
        recommended_crop_id=prim[0].crop_id if prim else None,
        recommendation_summary="Synthetic ranking fixture",
    )


def test_1_and_2_simple_two_crop_lp_known_solution_and_land_units():
    # Farm = 4.9421076 acres = 2.0 ha; Crop A returns 100k/ha, Crop B returns 60k/ha
    # Note: Crop B has HIGHER fake MCDA score (95 vs 55), proving financial objective maximizes net return (NOT MCDA)!
    farm = _make_farm(area_val=4.9421076, area_unit="acres")
    ranking = _synthetic_ranking(
        farm=farm,
        crops_spec=[
            {"crop_id": "crop_a", "crop_name": "Paddy", "net_return_per_ha": 100000.0, "cost_per_ha": 40000.0, "mcda_score": 55.0},
            {"crop_id": "crop_b", "crop_name": "Banana", "net_return_per_ha": 60000.0, "cost_per_ha": 20000.0, "mcda_score": 95.0},
        ],
    )
    res = farm_allocation_engine.allocate_land(farm=farm, ranking_response=ranking, run_sensitivity=False)
    assert res.allocation_engine_version == ALLOCATION_ENGINE_VERSION
    assert res.solver_method == SolverMethod.HIGHS_LP
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.uses_binary_variables is False
    assert res.farm_area_ha == pytest.approx(2.0, abs=1e-5)
    assert res.allocated_area_ha == pytest.approx(2.0, abs=1e-5)
    assert res.unused_area_ha == pytest.approx(0.0, abs=1e-5)
    by_id = {c.crop_id: c for c in res.crop_allocations}
    assert by_id["crop_a"].allocated_area_ha == pytest.approx(2.0, abs=1e-5)
    assert by_id["crop_b"].allocated_area_ha == pytest.approx(0.0, abs=1e-5)
    assert res.objective_value_inr == pytest.approx(200000.0, abs=1e-2)
    assert res.independent_validation is not None and res.independent_validation.is_valid is True


def test_3_verified_budget_constraint_and_inr_per_ha_semantics():
    # Known LP corner solution:
    # Area: x1 + x2 <= 2.0; Budget: 100k*x1 + 40k*x2 <= 140k
    # Returns: 120k*x1 + 60k*x2 -> slope check: 120/100 = 1.2 < 60/40 = 1.5 -> optimal at (1.0, 1.0)?
    # Wait: x1 + x2 = 2, 100*x1 + 40*x2 = 140 => 60*x1 = 60 => x1 = 1.0, x2 = 1.0 => Obj = 180,000!
    farm = _make_farm(area_val=2.0, available_budget_val=140000.0, available_budget_unit="INR", budget_enforced=True)
    ranking = _synthetic_ranking(
        farm=farm,
        crops_spec=[
            {"crop_id": "crop_1", "crop_name": "Banana", "net_return_per_ha": 120000.0, "cost_per_ha": 100000.0},
            {"crop_id": "crop_2", "crop_name": "Paddy", "net_return_per_ha": 60000.0, "cost_per_ha": 40000.0},
        ],
    )
    res = farm_allocation_engine.allocate_land(farm=farm, ranking_response=ranking, run_sensitivity=False)
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.budget_optimization_enforced is True
    by_id = {c.crop_id: c for c in res.crop_allocations}
    assert by_id["crop_1"].allocated_area_ha == pytest.approx(1.0, abs=1e-5)
    assert by_id["crop_2"].allocated_area_ha == pytest.approx(1.0, abs=1e-5)
    assert res.objective_value_inr == pytest.approx(180000.0, abs=1e-2)
    assert res.total_cultivation_cost_inr == pytest.approx(140000.0, abs=1e-2)

    # Same budget expressed as 70,000 INR/ha with explicit scope=PER_TOTAL_FARM_HA on 2.0 ha -> 140,000 INR total!
    farm_per_ha = _make_farm(
        area_val=2.0,
        available_budget_val=70000.0,
        available_budget_unit="INR/ha",
        budget_area_scope=ObservationAreaScope.PER_TOTAL_FARM_HA,
        budget_enforced=True,
    )
    res_per_ha = farm_allocation_engine.allocate_land(farm=farm_per_ha, ranking_response=ranking, run_sensitivity=False)
    assert res_per_ha.solver_status == SolverStatus.OPTIMAL
    assert res_per_ha.objective_value_inr == pytest.approx(180000.0, abs=1e-2)

    # Configured budget with missing amount or bad unit MUST halt as INSUFFICIENT_DATA (never drop!)
    farm_miss_budget = _make_farm(area_val=2.0, available_budget_val=None, budget_enforced=True)
    res_miss = farm_allocation_engine.allocate_land(farm=farm_miss_budget, ranking_response=ranking, run_sensitivity=False)
    assert res_miss.solver_status == SolverStatus.INSUFFICIENT_DATA

    farm_bad_budget = _make_farm(area_val=2.0, available_budget_val=100.0, available_budget_unit="quintal", budget_enforced=True)
    res_bad = farm_allocation_engine.allocate_land(farm=farm_bad_budget, ranking_response=ranking, run_sensitivity=False)
    assert res_bad.solver_status == SolverStatus.INSUFFICIENT_DATA


def test_4_and_5_verified_water_constraint_and_mixed_water_units():
    # 3.0 ha farm, total water cap = 6000 m3 (tested via m3 AND via 2000 m3/ha converted ONCE!)
    # Crop 1: return 150k/ha, water 4000 m3/ha; Crop 2: return 90k/ha, water 1000 m3/ha
    # Land: x1 + x2 <= 3.0; Water: 4000*x1 + 1000*x2 <= 6000 => 3000*x1 = 3000 => x1 = 1.0, x2 = 2.0 -> Obj = 330,000!
    farm_m3 = _make_farm(area_val=3.0, available_water_val=6000.0, available_water_unit="m3", water_budget_enforced=True)
    ranking_m3 = _synthetic_ranking(
        farm=farm_m3,
        crops_spec=[
            {"crop_id": "high_water", "crop_name": "Banana", "net_return_per_ha": 150000.0, "cost_per_ha": 50000.0, "net_irrig_m3_per_ha": 4000.0},
            {"crop_id": "low_water", "crop_name": "Groundnut", "net_return_per_ha": 90000.0, "cost_per_ha": 30000.0, "net_irrig_m3_per_ha": 1000.0},
        ],
    )
    res_m3 = farm_allocation_engine.allocate_land(farm=farm_m3, ranking_response=ranking_m3, run_sensitivity=False)
    assert res_m3.solver_status == SolverStatus.OPTIMAL
    assert res_m3.water_optimization_available is True
    by_id = {c.crop_id: c for c in res_m3.crop_allocations}
    assert by_id["high_water"].allocated_area_ha == pytest.approx(1.0, abs=1e-5)
    assert by_id["low_water"].allocated_area_ha == pytest.approx(2.0, abs=1e-5)
    assert res_m3.objective_value_inr == pytest.approx(330000.0, abs=1e-2)
    assert res_m3.total_irrigation_water_m3 == pytest.approx(6000.0, abs=1e-1)

    # Supply same water per hectare with explicit scope=PER_TOTAL_FARM_HA: 2000 m3/ha * 3.0 ha = 6000 m3 ONCE
    farm_ha = _make_farm(
        area_val=3.0,
        available_water_val=2000.0,
        available_water_unit="m3/ha",
        water_area_scope=ObservationAreaScope.PER_TOTAL_FARM_HA,
        water_budget_enforced=True,
    )
    res_ha = farm_allocation_engine.allocate_land(farm=farm_ha, ranking_response=ranking_m3, run_sensitivity=False)
    assert res_ha.solver_status == SolverStatus.OPTIMAL
    assert res_ha.total_irrigation_water_m3 == pytest.approx(6000.0, abs=1e-1)
    assert res_ha.objective_value_inr == pytest.approx(330000.0, abs=1e-2)

    # Incompatible water unit ('kg') -> INSUFFICIENT_DATA
    farm_bad_w = _make_farm(area_val=3.0, available_water_val=6000.0, available_water_unit="kg", water_budget_enforced=True)
    res_bad_w = farm_allocation_engine.allocate_land(farm=farm_bad_w, ranking_response=ranking_m3, run_sensitivity=False)
    assert res_bad_w.solver_status == SolverStatus.INSUFFICIENT_DATA


def test_6_7_8_missing_water_cost_and_net_return_safeguards():
    # #6 Missing water when NOT enforced -> optimizes land WITHOUT claiming allocation is water-constrained
    farm_no_water = _make_farm(area_val=2.0, water_budget_enforced=False)
    ranking_miss_w = _synthetic_ranking(
        farm=farm_no_water,
        crops_spec=[
            {"crop_id": "crop_ok", "crop_name": "Paddy", "net_return_per_ha": 80000.0, "cost_per_ha": 40000.0, "net_irrig_m3_per_ha": None},
            # #7 Missing cost -> NEVER treated as zero cost!
            {"crop_id": "no_cost", "crop_name": "Tapioca", "net_return_per_ha": 95000.0, "cost_per_ha": None, "net_irrig_m3_per_ha": None},
            # #8 Missing expected return -> NEVER optimized on MCDA score!
            {"crop_id": "no_return", "crop_name": "Pepper", "financial_status": "incomplete_data", "net_return_per_ha": None, "cost_per_ha": 30000.0, "mcda_score": 99.0},
        ],
    )
    res = farm_allocation_engine.allocate_land(farm=farm_no_water, ranking_response=ranking_miss_w, run_sensitivity=False)
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.water_optimization_available is False
    omitted_names = {o.constraint_name for o in res.omitted_constraints}
    assert "irrigation_water" in omitted_names
    assert "financial_budget" in omitted_names
    ex_cats = {e.crop_id: e.exclusion_category for e in res.excluded_crops}
    assert ex_cats["no_cost"] == "MISSING_COST"
    assert ex_cats["no_return"] == "MISSING_FINANCIAL_RETURN"
    assert [c.crop_id for c in res.crop_allocations if c.allocated_area_ha > 0] == ["crop_ok"]

    # #6b Enforced water budget when crop net irrigation is missing -> MUST return INSUFFICIENT_DATA (never assume 0!)
    farm_enf_w = _make_farm(area_val=2.0, available_water_val=5000.0, available_water_unit="m3", water_budget_enforced=True)
    res_enf_w = farm_allocation_engine.allocate_land(farm=farm_enf_w, ranking_response=ranking_miss_w, run_sensitivity=False)
    assert res_enf_w.solver_status == SolverStatus.INSUFFICIENT_DATA
    assert res_enf_w.water_optimization_available is False


def test_9_10_11_feasibility_exclusion_and_conditional_separation():
    # Integration through Stage A + M3 -> Stage B allocation:
    # Ginger in PUNCHA is INFEASIBLE (even at huge price!); Dragonfruit is INSUFFICIENT_DATA;
    # Paddy on RED_LOAMY is CONDITIONALLY_FEASIBLE; Groundnut is FEASIBLE!
    farm = _make_farm(
        season="PUNCHA",
        planting_month=12,
        soil_type="RED_LOAMY",
        drainage="WELL_DRAINED",
        area_val=2.0,
        seasonal_rain_mm=650.0,
    )
    costs = {
        "Groundnut": [{"category": "seeds", "amount": 25000.0, "unit": "INR/hectare"}],
        "Ginger": [{"category": "seeds", "amount": 30000.0, "unit": "INR/hectare"}],
        "Paddy": [{"category": "seeds", "amount": 25000.0, "unit": "INR/hectare"}],
    }
    prices = {
        "Groundnut": {"price": 6000.0, "unit": "quintal"},
        "Ginger": {"price": 50000.0, "unit": "quintal"},
        "Paddy": {"price": 8000.0, "unit": "quintal"},
    }
    res_primary = farm_allocation_engine.allocate_land(
        farm=farm,
        crops=["Groundnut", "Ginger", "Dragonfruit", "Paddy"],
        farmer_costs_by_crop=costs,
        farmer_prices_by_crop=prices,
        run_sensitivity=False,
    )
    assert res_primary.solver_status == SolverStatus.OPTIMAL
    assert res_primary.is_conditional_scenario is False
    ex_by_id = {e.crop_id: e for e in res_primary.excluded_crops}
    assert ex_by_id["ginger"].exclusion_category == "INFEASIBLE"
    assert ex_by_id["ginger"].allocated_area_ha == 0.0
    assert ex_by_id["dragonfruit"].exclusion_category == "INSUFFICIENT_DATA"
    cond_by_id = {c.crop_id: c for c in res_primary.conditional_crops_separated}
    assert "paddy" in cond_by_id and cond_by_id["paddy"].allocated_area_ha == 0.0
    active = {c.crop_id for c in res_primary.crop_allocations if c.allocated_area_ha > 0}
    assert active == {"groundnut"}

    # Experimental conditional inclusion MUST explicitly label scenario conditional with warnings
    res_cond = farm_allocation_engine.allocate_land(
        farm=farm,
        crops=["Groundnut", "Paddy"],
        farmer_costs_by_crop=costs,
        farmer_prices_by_crop=prices,
        include_conditional_crops=True,
        run_sensitivity=False,
    )
    assert res_cond.is_conditional_scenario is True
    assert any("conditional" in w.lower() for w in res_cond.warnings)


def test_12_and_13_optional_milp_min_area_and_max_area_bounds():
    # Farm = 2.0 ha
    # Crop A: return 100k/ha, max_area=1.2 ha (continuous)
    # Crop B: return 90k/ha, semi-continuous MILP min=0.5 ha, max=1.5 ha -> selected (y=1) at 0.8 ha!
    # Crop C: return 85k/ha, semi-continuous MILP min=1.0 ha, max=1.5 ha -> cannot fit 1.0 ha profitably with A -> skipped (y=0, x=0)!
    farm = _make_farm(area_val=2.0)
    ranking = _synthetic_ranking(
        farm=farm,
        crops_spec=[
            {"crop_id": "crop_a", "crop_name": "Banana", "net_return_per_ha": 100000.0, "cost_per_ha": 30000.0},
            {"crop_id": "crop_b", "crop_name": "Paddy", "net_return_per_ha": 90000.0, "cost_per_ha": 30000.0},
            {"crop_id": "crop_c", "crop_name": "Vegetables", "net_return_per_ha": 85000.0, "cost_per_ha": 30000.0},
        ],
    )
    bounds = {
        "crop_a": CropAreaBound(max_area_ha=1.2, source="Farmer cap"),
        "crop_b": CropAreaBound(min_area_ha=0.5, max_area_ha=1.5, must_plant=False, source="Verified min block"),
        "crop_c": CropAreaBound(min_area_ha=1.0, max_area_ha=1.5, must_plant=False, source="Verified min block"),
    }
    res = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        crop_bounds=bounds,
        run_sensitivity=False,
    )
    assert res.solver_method == SolverMethod.HIGHS_MILP
    assert res.uses_binary_variables is True
    assert res.solver_status == SolverStatus.OPTIMAL
    by_id = {c.crop_id: c for c in res.crop_allocations}
    assert by_id["crop_a"].allocated_area_ha == pytest.approx(1.2, abs=1e-5)
    assert by_id["crop_b"].allocated_area_ha == pytest.approx(0.8, abs=1e-5)
    assert by_id["crop_b"].selected_binary_y == 1
    assert by_id["crop_c"].allocated_area_ha == pytest.approx(0.0, abs=1e-5)
    assert by_id["crop_c"].selected_binary_y == 0
    assert res.objective_value_inr == pytest.approx(192000.0, abs=1e-2)
    assert res.independent_validation is not None and res.independent_validation.is_valid is True


def test_14_unused_land_when_economically_optimal():
    # Two negative-return crops (losing money per ha) on 2.0 ha -> optimal is 0.0 ha planted (2.0 ha unused)!
    farm = _make_farm(area_val=2.0)
    ranking_loss = _synthetic_ranking(
        farm=farm,
        crops_spec=[
            {"crop_id": "loss_a", "crop_name": "Paddy", "net_return_per_ha": -15000.0, "cost_per_ha": 60000.0},
            {"crop_id": "loss_b", "crop_name": "Banana", "net_return_per_ha": -5000.0, "cost_per_ha": 50000.0},
        ],
    )
    res = farm_allocation_engine.allocate_land(farm=farm, ranking_response=ranking_loss, run_sensitivity=False)
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.allocated_area_ha == pytest.approx(0.0, abs=1e-5)
    assert res.unused_area_ha == pytest.approx(2.0, abs=1e-5)
    assert res.objective_value_inr == pytest.approx(0.0, abs=1e-2)


def test_15_and_16_and_17_infeasible_solver_error_and_independent_validation():
    # #15 Infeasible mathematical model: mandatory min areas sum to 2.5 ha on a 2.0 ha farm
    farm = _make_farm(area_val=2.0)
    ranking = _synthetic_ranking(
        farm=farm,
        crops_spec=[
            {"crop_id": "c1", "crop_name": "Paddy", "net_return_per_ha": 90000.0, "cost_per_ha": 30000.0},
            {"crop_id": "c2", "crop_name": "Banana", "net_return_per_ha": 110000.0, "cost_per_ha": 40000.0},
        ],
    )
    res_inf = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        crop_bounds={
            "c1": CropAreaBound(min_area_ha=1.3, must_plant=True, source="Mandatory commitment"),
            "c2": CropAreaBound(min_area_ha=1.2, must_plant=True, source="Mandatory commitment"),
        },
        run_sensitivity=False,
    )
    assert res_inf.solver_status == SolverStatus.INFEASIBLE
    assert res_inf.objective_value_inr is None

    # #16 Solver error handling: failing solver_fn MUST map to SOLVER_ERROR, never OPTIMAL
    def _broken_solver(**kwargs):
        return LowLevelSolveResult(
            status=SolverStatus.SOLVER_ERROR,
            method=SolverMethod.HIGHS_LP,
            uses_binary=False,
            message="Simulated HiGHS numerical failure",
            runtime_ms=1.0,
            objective_inr=None,
            x_by_crop=None,
            y_by_crop=None,
        )

    err_engine = FarmAllocationEngine(solver_fn=_broken_solver)
    res_err = err_engine.allocate_land(farm=farm, ranking_response=ranking, run_sensitivity=False)
    assert res_err.solver_status == SolverStatus.SOLVER_ERROR
    assert res_err.crop_allocations == []

    # #17 Independent validator catches a buggy solver that lies about OPTIMAL while exceeding land/budget!
    def _lying_solver(**kwargs):
        return LowLevelSolveResult(
            status=SolverStatus.OPTIMAL,
            method=SolverMethod.HIGHS_LP,
            uses_binary=False,
            message="Claimed optimal",
            runtime_ms=1.0,
            objective_inr=300000.0,
            x_by_crop={"c1": 2.0, "c2": 1.0},  # 3.0 ha > 2.0 ha farm!
            y_by_crop={"c1": None, "c2": None},
        )

    tamper_engine = FarmAllocationEngine(solver_fn=_lying_solver)
    res_caught = tamper_engine.allocate_land(farm=farm, ranking_response=ranking, run_sensitivity=False)
    assert res_caught.independent_validation is not None
    assert res_caught.independent_validation.is_valid is False
    assert res_caught.solver_status == SolverStatus.SOLVER_ERROR


def test_18_19_20_repeatability_sensitivity_and_no_probabilities():
    farm = _make_farm(
        area_val=2.0,
        available_budget_val=150000.0,
        available_budget_unit="INR",
        budget_enforced=True,
        available_water_val=5000.0,
        available_water_unit="m3",
        water_budget_enforced=True,
    )
    ranking = _synthetic_ranking(
        farm=farm,
        crops_spec=[
            {
                "crop_id": "paddy",
                "crop_name": "Paddy",
                "net_return_per_ha": 70000.0,
                "conservative_per_ha": 50000.0,
                "optimistic_per_ha": 90000.0,
                "cost_per_ha": 40000.0,
                "net_irrig_m3_per_ha": 3500.0,
            },
            {
                "crop_id": "groundnut",
                "crop_name": "Groundnut",
                "net_return_per_ha": 65000.0,
                "conservative_per_ha": 55000.0,
                "optimistic_per_ha": 75000.0,
                "cost_per_ha": 30000.0,
                "net_irrig_m3_per_ha": 1000.0,
            },
        ],
    )
    r1 = farm_allocation_engine.allocate_land(farm=farm, ranking_response=ranking, run_sensitivity=True)
    r2 = farm_allocation_engine.allocate_land(farm=farm, ranking_response=ranking, run_sensitivity=True)

    # #18 Deterministic repeatability
    assert [(c.crop_id, c.allocated_area_ha) for c in r1.crop_allocations] == [
        (c.crop_id, c.allocated_area_ha) for c in r2.crop_allocations
    ]
    assert r1.objective_value_inr == r2.objective_value_inr

    # #19 Sensitivity recomputation across conservative, budget +/-15%, water +/-15%, return +/-10%
    sens = r1.sensitivity_analysis
    assert sens is not None
    sc_names = {s.scenario_name for s in sens.scenarios}
    assert {
        "baseline",
        "conservative_financial_scenarios",
        "budget_minus_15pct",
        "budget_plus_15pct",
        "water_minus_15pct",
        "water_plus_15pct",
        "expected_return_minus_10pct",
        "expected_return_plus_10pct",
    }.issubset(sc_names)
    base_sc = next(s for s in sens.scenarios if s.scenario_name == "baseline")
    assert base_sc.objective_delta_inr == pytest.approx(0.0, abs=1e-2)
    assert all(abs(d) <= 1e-6 for d in base_sc.area_changes_from_baseline_ha.values())

    # #20 No fabricated probabilities
    assert r1.scenario_return_summary is not None and r1.scenario_return_summary.available is True
    assert "not a probability" in r1.scenario_return_summary.disclaimer.lower()
    assert "do not assign occurrence probabilities" in sens.disclaimer.lower()


def test_21_and_22_financial_unit_consistency_and_objective_recomputation():
    # Integration with real DB market prices: Coconut ('piece') rejected on incompatible yield unit,
    # Paddy ('quintal') allocated cleanly and objective equals sum(x_i * r_i) exactly!
    db = SessionLocal()
    tag = uuid.uuid4().hex[:8]
    try:
        base_day = date(2026, 2, 1)
        for i, p in enumerate((2500.0, 2600.0, 2800.0)):
            db.add(MarketPriceTrend(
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
                official_source="AGMARKNET Alloc Test",
                dedupe_key=f"alloc_paddy_{tag}_{i}",
            ))
        db.add(MarketPriceTrend(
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
            official_source="AGMARKNET Alloc Test",
            dedupe_key=f"alloc_coconut_{tag}",
        ))
        db.add(CultivationCostRecord(
            crop="Paddy",
            cost_category="seeds_and_seedlings",
            amount=Decimal("25000.00"),
            unit="INR/hectare",
            state="Kerala",
            district="Palakkad",
            effective_date=base_day,
            source="DES Kerala Alloc Test",
            dedupe_key=f"alloc_cost_paddy_{tag}",
        ))
        db.commit()

        farm = _make_farm(area_val=2.0, available_budget_val=200000.0, budget_enforced=True)
        res = farm_allocation_engine.allocate_land(
            farm=farm,
            crops=["Paddy", "Coconut"],
            include_conditional_crops=True,
            db=db,
        )
        assert res.solver_status == SolverStatus.OPTIMAL
        ex_by_id = {e.crop_id: e for e in res.excluded_crops}
        assert ex_by_id["coconut"].exclusion_category == "INCOMPATIBLE_UNIT"

        # Independent recomputation check (#22)
        recomputed_obj = sum(
            c.allocated_area_ha * c.expected_net_return_per_ha_inr
            for c in res.crop_allocations
        )
        assert res.objective_value_inr == pytest.approx(recomputed_obj, abs=1.0)
        assert res.independent_validation is not None and res.independent_validation.is_valid is True
        assert res.independent_validation.objective_difference_inr <= 1.0
    finally:
        db.close()


def test_audit1_solver_status_mappings_time_limits_and_unbounded():
    # Direct HiGHS exit code mapping verification (linprog + milp share 0..4 codes)
    assert _map_highs_status(0, has_primal=True) == SolverStatus.OPTIMAL
    assert _map_highs_status(0, has_primal=False) == SolverStatus.SOLVER_ERROR
    assert _map_highs_status(1, has_primal=True) == SolverStatus.FEASIBLE
    assert _map_highs_status(1, has_primal=False) == SolverStatus.TIME_LIMIT
    assert _map_highs_status(2, has_primal=False) == SolverStatus.INFEASIBLE
    assert _map_highs_status(3, has_primal=False) == SolverStatus.UNBOUNDED
    assert _map_highs_status(4, has_primal=False) == SolverStatus.SOLVER_ERROR

    # Real SciPy unbounded LP check (max 100*x with no upper farm/box limit -> UNBOUNDED)
    unbounded_cand = [
        CandidateOptSpec(
            crop_id="unb",
            crop_name="UnboundedCrop",
            expected_return_per_ha_inr=100.0,
            cost_per_ha_inr=10.0,
            net_irrigation_m3_per_ha=None,
            min_area_ha=0.0,
            max_area_ha=float("inf"),
            must_plant=False,
        )
    ]
    unb_res = solve_linear_farm_allocation(
        candidates=unbounded_cand,
        farm_area_ha=float("inf"),
        budget_limit_inr=None,
        water_limit_m3=None,
    )
    assert unb_res.status == SolverStatus.UNBOUNDED
    assert unb_res.x_by_crop is None

    # Real SciPy MILP time_limit=0.0 without incumbent -> TIME_LIMIT, zero fabricated allocation
    milp_cands = [
        CandidateOptSpec(
            crop_id=f"c_{i}",
            crop_name=f"Crop {i}",
            expected_return_per_ha_inr=50000.0 + i * 1000.0,
            cost_per_ha_inr=20000.0 + i * 500.0,
            net_irrigation_m3_per_ha=1000.0,
            min_area_ha=0.4,
            max_area_ha=2.0,
            must_plant=False,
        )
        for i in range(4)
    ]
    tl_res = solve_linear_farm_allocation(
        candidates=milp_cands,
        farm_area_ha=3.0,
        budget_limit_inr=70000.0,
        water_limit_m3=None,
        solver_options={"time_limit": 0.0},
    )
    assert tl_res.status in (SolverStatus.TIME_LIMIT, SolverStatus.FEASIBLE)
    if tl_res.status == SolverStatus.TIME_LIMIT:
        assert tl_res.x_by_crop is None

    # Time limit with VALID feasible incumbent -> validated and returned strictly as FEASIBLE (NEVER OPTIMAL)
    farm = _make_farm(area_val=2.0, available_budget_val=150000.0, budget_enforced=True)
    ranking = _synthetic_ranking(
        farm=farm,
        crops_spec=[
            {"crop_id": "c1", "crop_name": "Paddy", "net_return_per_ha": 80000.0, "cost_per_ha": 50000.0},
            {"crop_id": "c2", "crop_name": "Groundnut", "net_return_per_ha": 70000.0, "cost_per_ha": 40000.0},
        ],
    )

    def _valid_time_limited_solver(**kwargs):
        return LowLevelSolveResult(
            status=SolverStatus.FEASIBLE,
            method=SolverMethod.HIGHS_LP,
            uses_binary=False,
            message="Iteration or time limit reached with feasible incumbent",
            runtime_ms=5.0,
            objective_inr=150000.0,
            x_by_crop={"c1": 1.0, "c2": 1.0},  # total cost 90k <= 150k, area 2.0 <= 2.0
            y_by_crop={"c1": None, "c2": None},
            raw_status_code=1,
        )

    feas_engine = FarmAllocationEngine(solver_fn=_valid_time_limited_solver)
    res_feas = feas_engine.allocate_land(farm=farm, ranking_response=ranking, run_sensitivity=False)
    assert res_feas.solver_status == SolverStatus.FEASIBLE
    assert res_feas.solver_status != SolverStatus.OPTIMAL
    assert res_feas.independent_validation is not None and res_feas.independent_validation.is_valid is True
    assert res_feas.allocated_area_ha == pytest.approx(2.0, abs=1e-5)

    # Time limit WITHOUT usable / valid incumbent -> discarded, zero allocations returned!
    def _invalid_time_limited_solver(**kwargs):
        return LowLevelSolveResult(
            status=SolverStatus.FEASIBLE,
            method=SolverMethod.HIGHS_LP,
            uses_binary=False,
            message="Time limit with bad incumbent",
            runtime_ms=5.0,
            objective_inr=400000.0,
            x_by_crop={"c1": 5.0, "c2": 0.0},  # Violates 2.0 ha & 150k budget!
            y_by_crop={"c1": None, "c2": None},
            raw_status_code=1,
        )

    bad_inc_engine = FarmAllocationEngine(solver_fn=_invalid_time_limited_solver)
    res_bad_inc = bad_inc_engine.allocate_land(farm=farm, ranking_response=ranking, run_sensitivity=False)
    assert res_bad_inc.solver_status == SolverStatus.TIME_LIMIT
    assert res_bad_inc.crop_allocations == []
    assert res_bad_inc.objective_value_inr is None
    assert res_bad_inc.independent_validation is not None and res_bad_inc.independent_validation.is_valid is False

    def _no_incumbent_time_limit_solver(**kwargs):
        return LowLevelSolveResult(
            status=SolverStatus.TIME_LIMIT,
            method=SolverMethod.HIGHS_MILP,
            uses_binary=True,
            message="Time limit reached before any incumbent was found",
            runtime_ms=5.0,
            objective_inr=None,
            x_by_crop=None,
            y_by_crop=None,
            raw_status_code=1,
        )

    no_inc_res = FarmAllocationEngine(solver_fn=_no_incumbent_time_limit_solver).allocate_land(
        farm=farm, ranking_response=ranking, run_sensitivity=False
    )
    assert no_inc_res.solver_status == SolverStatus.TIME_LIMIT
    assert no_inc_res.crop_allocations == []


def test_audit2_budget_semantics_scopes_zero_negative_and_partial_area():
    # Setup: 3.0 ha farm, water cap limits planting to at most 1.5 ha (so farm_area=3.0 != allocated_area=1.5!).
    # Crop A: return 200k/ha, cost 150k/ha, water 2000 m3/ha (capped by max 1.0 ha) -> costly crop
    # Crop B: return 80k/ha, cost 50k/ha, water 2000 m3/ha -> low-cost blending crop
    # Farm has water = 3000 m3 -> total allocated area <= 1.5 ha!
    # Now budget = 100,000 INR/ha:
    # - Under PER_TOTAL_FARM_HA: 100k * 3.0 = 300,000 INR pool -> can plant 1.0 A (150k) + 0.5 B (25k) = 175k <= 300k!
    # - Under PER_CULTIVATED_HA: 100k * sum(x_i) = 100k * 1.5 = 150k -> MUST shift to 0.75 A (112.5k) + 0.75 B (37.5k) = 150k!
    farm_base_kwargs = dict(
        area_val=3.0,
        available_water_val=3000.0,
        available_water_unit="m3",
        water_budget_enforced=True,
        available_budget_val=100000.0,
        available_budget_unit="INR/ha",
        budget_enforced=True,
    )
    farm_total_ha = _make_farm(**farm_base_kwargs, budget_area_scope=ObservationAreaScope.PER_TOTAL_FARM_HA)
    ranking = _synthetic_ranking(
        farm=farm_total_ha,
        crops_spec=[
            {"crop_id": "costly_a", "crop_name": "Banana", "net_return_per_ha": 200000.0, "cost_per_ha": 150000.0, "net_irrig_m3_per_ha": 2000.0},
            {"crop_id": "cheap_b", "crop_name": "Groundnut", "net_return_per_ha": 80000.0, "cost_per_ha": 50000.0, "net_irrig_m3_per_ha": 2000.0},
        ],
    )
    bounds = {"costly_a": CropAreaBound(max_area_ha=1.0, source="Crop A plot cap")}

    res_tot_basis = farm_allocation_engine.allocate_land(
        farm=farm_total_ha, ranking_response=ranking, crop_bounds=bounds, run_sensitivity=True
    )
    assert res_tot_basis.solver_status == SolverStatus.OPTIMAL
    assert res_tot_basis.allocated_area_ha == pytest.approx(1.5, abs=1e-5)  # farm_area=3.0 != allocated=1.5
    assert res_tot_basis.total_cultivation_cost_inr == pytest.approx(175000.0, abs=1.0)
    assert res_tot_basis.total_cultivation_cost_inr <= 300000.0

    farm_cult_basis = _make_farm(**farm_base_kwargs, budget_area_scope=ObservationAreaScope.PER_CULTIVATED_HA)
    res_cult_basis = farm_allocation_engine.allocate_land(
        farm=farm_cult_basis, ranking_response=ranking, crop_bounds=bounds, run_sensitivity=True
    )
    assert res_cult_basis.solver_status == SolverStatus.OPTIMAL
    assert res_cult_basis.allocated_area_ha == pytest.approx(1.5, abs=1e-5)
    by_id_cult = {c.crop_id: c for c in res_cult_basis.crop_allocations}
    assert by_id_cult["costly_a"].allocated_area_ha == pytest.approx(0.75, abs=1e-5)
    assert by_id_cult["cheap_b"].allocated_area_ha == pytest.approx(0.75, abs=1e-5)
    assert res_cult_basis.total_cultivation_cost_inr == pytest.approx(150000.0, abs=1.0)
    assert res_cult_basis.total_cultivation_cost_inr <= 100000.0 * res_cult_basis.allocated_area_ha + 1e-2
    assert res_cult_basis.independent_validation is not None and res_cult_basis.independent_validation.is_valid is True

    # Unknown area scope on INR/ha MUST NOT assume farm_area_ha!
    farm_ambig_b = _make_farm(**farm_base_kwargs, budget_area_scope=ObservationAreaScope.UNSPECIFIED)
    res_ambig_b = farm_allocation_engine.allocate_land(farm=farm_ambig_b, ranking_response=ranking, run_sensitivity=False)
    assert res_ambig_b.solver_status == SolverStatus.INSUFFICIENT_DATA
    assert "budget_area_scope" in res_ambig_b.missing_inputs

    # Zero budget -> 0.0 ha planted (cost 0.0 <= 0.0) when optional, INFEASIBLE when must_plant=True
    farm_zero_b = _make_farm(area_val=2.0, available_budget_val=0.0, available_budget_unit="INR", budget_enforced=True)
    res_zero_b = farm_allocation_engine.allocate_land(farm=farm_zero_b, ranking_response=ranking, run_sensitivity=False)
    assert res_zero_b.solver_status == SolverStatus.OPTIMAL
    assert res_zero_b.allocated_area_ha == pytest.approx(0.0, abs=1e-6)
    assert res_zero_b.total_cultivation_cost_inr == 0.0

    # Negative budget rejected by BudgetConstraint validator AND if constructed via model_construct
    with pytest.raises(ValueError):
        BudgetConstraint(enforced=True, available_budget_inr=_avail(-1000.0, "INR"))
    neg_b_obj = BudgetConstraint.model_construct(enforced=True, available_budget_inr=_avail(-1000.0, "INR"))
    farm_neg_b = farm_zero_b.model_copy(update={"budget": neg_b_obj})
    res_neg_b = farm_allocation_engine.allocate_land(farm=farm_neg_b, ranking_response=ranking, run_sensitivity=False)
    assert res_neg_b.solver_status == SolverStatus.INSUFFICIENT_DATA


def test_audit3_water_observation_scopes_cultivated_vs_farm_and_unknown_basis():
    # Setup: 3.0 ha farm, water supply = 2000 m3/ha
    # Crop 1: return 150k/ha, net irrig 4000 m3/ha (high water)
    # Crop 2: return 90k/ha, net irrig 1000 m3/ha, max_area = 1.0 ha!
    # Under PER_TOTAL_FARM_HA: total cap = 2000 * 3.0 = 6000 m3 -> Crop 2 = 1.0 ha (1000 m3), remaining 5000 m3 allows Crop 1 = 1.25 ha -> Total alloc = 2.25 ha, water = 6000 m3!
    # Under PER_CULTIVATED_HA: sum(x_i * req_i) <= 2000 * (x1 + x2) => 2000*x1 <= 1000*x2 => x1 <= 0.5*x2 = 0.5 ha -> Crop 2 = 1.0 ha, Crop 1 = 0.5 ha -> Total alloc = 1.5 ha, water = 3000 m3!
    common_water = dict(
        area_val=3.0,
        available_water_val=2000.0,
        available_water_unit="m3/ha",
    )
    farm_tot_w = _make_farm(**common_water, water_area_scope=ObservationAreaScope.PER_TOTAL_FARM_HA, water_budget_enforced=True)
    ranking_w = _synthetic_ranking(
        farm=farm_tot_w,
        crops_spec=[
            {"crop_id": "w_high", "crop_name": "Banana", "net_return_per_ha": 150000.0, "cost_per_ha": 40000.0, "net_irrig_m3_per_ha": 4000.0},
            {"crop_id": "w_low", "crop_name": "Groundnut", "net_return_per_ha": 90000.0, "cost_per_ha": 20000.0, "net_irrig_m3_per_ha": 1000.0},
        ],
    )
    bounds_w = {"w_low": CropAreaBound(max_area_ha=1.0, source="Market cap")}

    res_tot_w = farm_allocation_engine.allocate_land(farm=farm_tot_w, ranking_response=ranking_w, crop_bounds=bounds_w, run_sensitivity=True)
    assert res_tot_w.solver_status == SolverStatus.OPTIMAL
    by_tot = {c.crop_id: c for c in res_tot_w.crop_allocations}
    assert by_tot["w_low"].allocated_area_ha == pytest.approx(1.0, abs=1e-5)
    assert by_tot["w_high"].allocated_area_ha == pytest.approx(1.25, abs=1e-5)
    assert res_tot_w.total_irrigation_water_m3 == pytest.approx(6000.0, abs=1e-1)

    farm_cult_w = _make_farm(**common_water, water_area_scope=ObservationAreaScope.PER_CULTIVATED_HA, water_budget_enforced=True)
    res_cult_w = farm_allocation_engine.allocate_land(farm=farm_cult_w, ranking_response=ranking_w, crop_bounds=bounds_w, run_sensitivity=True)
    assert res_cult_w.solver_status == SolverStatus.OPTIMAL
    by_cult = {c.crop_id: c for c in res_cult_w.crop_allocations}
    assert by_cult["w_low"].allocated_area_ha == pytest.approx(1.0, abs=1e-5)
    assert by_cult["w_high"].allocated_area_ha == pytest.approx(0.5, abs=1e-5)
    assert res_cult_w.total_irrigation_water_m3 == pytest.approx(3000.0, abs=1e-1)
    assert res_cult_w.independent_validation is not None and res_cult_w.independent_validation.is_valid is True

    # Unknown area basis (`UNSPECIFIED`) with non-enforced water -> marks water constraint unavailable rather than assuming farm_area_ha!
    farm_unk_opt = _make_farm(**common_water, water_area_scope=ObservationAreaScope.UNSPECIFIED, water_budget_enforced=False)
    res_unk_opt = farm_allocation_engine.allocate_land(farm=farm_unk_opt, ranking_response=ranking_w, crop_bounds=bounds_w, run_sensitivity=False)
    assert res_unk_opt.solver_status == SolverStatus.OPTIMAL
    assert res_unk_opt.water_optimization_available is False
    assert "water_area_scope" in res_unk_opt.missing_inputs
    assert any(c.constraint_name == "irrigation_water" and not c.enforced for c in res_unk_opt.omitted_constraints)

    # Unknown area basis with water_budget_enforced=True -> INSUFFICIENT_DATA cleanly!
    farm_unk_enf = _make_farm(**common_water, water_area_scope=ObservationAreaScope.UNSPECIFIED, water_budget_enforced=True)
    res_unk_enf = farm_allocation_engine.allocate_land(farm=farm_unk_enf, ranking_response=ranking_w, run_sensitivity=False)
    assert res_unk_enf.solver_status == SolverStatus.INSUFFICIENT_DATA


def test_audit4_milp_binary_necessity_must_plant_and_contradictory_bounds():
    farm = _make_farm(area_val=2.0)
    ranking = _synthetic_ranking(
        farm=farm,
        crops_spec=[
            {"crop_id": "crop_a", "crop_name": "Banana", "net_return_per_ha": 100000.0, "cost_per_ha": 30000.0},
            {"crop_id": "crop_b", "crop_name": "Paddy", "net_return_per_ha": 60000.0, "cost_per_ha": 20000.0},
        ],
    )

    # 1) must_plant=True uses continuous box LP (NEVER creates unnecessary binary y_i variables!)
    res_must = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        crop_bounds={"crop_b": CropAreaBound(min_area_ha=0.6, max_area_ha=1.5, must_plant=True, source="Mandatory food crop")},
        run_sensitivity=False,
    )
    assert res_must.solver_method == SolverMethod.HIGHS_LP
    assert res_must.uses_binary_variables is False
    assert res_must.solver_status == SolverStatus.OPTIMAL
    by_must = {c.crop_id: c for c in res_must.crop_allocations}
    assert by_must["crop_b"].allocated_area_ha == pytest.approx(0.6, abs=1e-5)
    assert by_must["crop_a"].allocated_area_ha == pytest.approx(1.4, abs=1e-5)
    assert by_must["crop_b"].selected_binary_y is None

    # 2) Contradictory explicit CropAreaBound (min > max) rejected in schema AND min > farm_area rejected cleanly
    with pytest.raises(ValueError):
        CropAreaBound(min_area_ha=1.5, max_area_ha=1.0, source="Broken")

    res_contra = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        crop_bounds={"crop_a": CropAreaBound(min_area_ha=2.5, must_plant=False, source="Exceeds 2.0 ha farm")},
        run_sensitivity=False,
    )
    assert res_contra.solver_status == SolverStatus.INFEASIBLE
    assert res_contra.crop_allocations == []

    # 3) Direct solver rejects contradictory candidate spec cleanly instead of widening ub
    direct_bad = solve_linear_farm_allocation(
        candidates=[
            CandidateOptSpec(
                crop_id="bad",
                crop_name="BadCrop",
                expected_return_per_ha_inr=50000.0,
                cost_per_ha_inr=10000.0,
                net_irrigation_m3_per_ha=None,
                min_area_ha=1.5,
                max_area_ha=1.0,
                must_plant=True,
            )
        ],
        farm_area_ha=2.0,
        budget_limit_inr=None,
        water_limit_m3=None,
    )
    assert direct_bad.status == SolverStatus.INFEASIBLE

    # 4) Independent validator catches binary linking violation (y=1 with x < min_area, and y=0 with must_plant=True)
    bad_item = res_must.crop_allocations[0].model_copy(
        update={
            "allocated_area_ha": 0.2,
            "applied_min_area_ha": 0.6,
            "applied_max_area_ha": 1.5,
            "selected_binary_y": 1,
            "must_plant": True,
        }
    )
    val_report = validate_allocation_solution(
        crop_allocations=[bad_item],
        excluded_crops=[],
        conditional_crops_separated=[],
        farm_area_ha=2.0,
        available_budget_inr=None,
        available_water_m3=None,
        solver_reported_objective_inr=bad_item.allocated_area_ha * bad_item.expected_net_return_per_ha_inr,
    )
    assert val_report.is_valid is False
    assert val_report.violations
