"""Acceptance tests for Task 2: Dimensionally Correct Annualized Objective & Season-Indexed Land."""

from typing import Any, Dict, List, Optional

import pytest

from app.intelligence.decision.allocation import cycles_per_year, farm_allocation_engine
from app.intelligence.decision.allocation_models import (
    CropAllocationItem,
    FarmAllocationResponse,
    SolverStatus,
)
from app.intelligence.decision.allocation_validation import validate_allocation_solution
from app.intelligence.decision.catalog_adapter import crop_catalog_adapter
from app.intelligence.decision.models import (
    CropAgronomicRequirements,
    CropFeasibilityResult,
    FarmProfileSpec,
    FeasibilityStatus,
    LandAvailability,
    MissingDataStatus,
    ObservationAreaScope,
    ProvenanceObservation,
    WaterAvailability,
    WaterBalanceBreakdown,
)
from app.intelligence.decision.ranking_models import (
    CropRankingResponse,
    FinancialSummarySnapshot,
    MCDAWeightConfig,
    RankedCropRecommendation,
    RiskAssessmentBreakdown,
)


def _obs(val: float, unit: str, source: str = "test-suite") -> ProvenanceObservation[float]:
    return ProvenanceObservation(
        value=val,
        unit=unit,
        source=source,
        missing_status=MissingDataStatus.AVAILABLE,
    )


def _make_farm(area_ha: float = 1.0, season: Optional[str] = "ANNUAL", water_m3: Optional[float] = 5000.0) -> FarmProfileSpec:
    water = (
        WaterAvailability(
            irrigation_available=_obs(True, "bool"),
            available_water_m3=_obs(water_m3, "m3"),
            water_area_scope=ObservationAreaScope.TOTAL_FARM,
            water_budget_enforced=True,
        )
        if water_m3 is not None
        else WaterAvailability(irrigation_available=_obs(True, "bool"))
    )
    return FarmProfileSpec(
        district="Palakkad",
        state="Kerala",
        season=season,
        land=LandAvailability(total_available_ha=_obs(area_ha, "ha")),
        water=water,
    )


def _synthetic_ranking(specs: List[Dict[str, Any]], farm_area_ha: float = 1.0) -> CropRankingResponse:
    recs: List[RankedCropRecommendation] = []
    for idx, sp in enumerate(specs, start=1):
        cid = sp["crop_id"]
        cname = sp["crop_name"]
        net_per_ha = float(sp["net_return_per_ha"])
        cost_per_ha = float(sp.get("cost_per_ha", 20000.0))
        feas = CropFeasibilityResult(
            crop_id=cid,
            crop_name=cname,
            status=FeasibilityStatus.FEASIBLE,
            region_verification="VERIFIED",
            region="Kerala (Palakkad)",
            suitable_seasons=["ALL"],
            water_balance=WaterBalanceBreakdown(
                total_crop_water_demand_m3_per_ha=_obs(1000, "m3/ha"),
                effective_rainfall_m3_per_ha=_obs(0, "m3/ha"),
                soil_moisture_contribution_m3_per_ha=_obs(0, "m3/ha"),
                actual_irrigation_requirement_m3_per_ha=_obs(1000, "m3/ha"),
                available_irrigation_water_m3=_obs(2000, "m3"),
            ) if sp.get("water") else None,
            reasons=["Eligible for optimization"],
        )
        recs.append(
            RankedCropRecommendation(
                crop_id=cid,
                crop_name=cname,
                canonical_market_name=cname,
                feasibility_status=FeasibilityStatus.FEASIBLE,
                recommendation_tier="PRIMARY_RANKED",
                priority_rank=idx,
                total_score=80.0,
                observed_weighted_sum=80.0,
                evidence_coverage_pct=100.0,
                meets_evidence_threshold=True,
                is_provisional=False,
                evidence_quality="HIGH",
                criterion_scores=[],
                financial_summary=FinancialSummarySnapshot(
                    financial_status="complete",
                    expected_revenue_inr=(net_per_ha + cost_per_ha) * farm_area_ha,
                    cultivation_investment_inr=cost_per_ha * farm_area_ha,
                    total_costs_inr=cost_per_ha * farm_area_ha,
                    cost_per_ha_inr=cost_per_ha,
                    expected_net_return_inr=net_per_ha * farm_area_ha,
                    expected_net_return_per_ha_inr=net_per_ha,
                    forecast_status="VALIDATED",
                ),
                risk_assessment=RiskAssessmentBreakdown(),
                feasibility=feas,
                rank_explanation="Synthetic test crop.",
            )
        )
    return CropRankingResponse(
        weight_configuration=MCDAWeightConfig(),
        farm_context={"district": "Palakkad", "state": "Kerala"},
        primary_ranked_crops=recs,
        recommendation_summary="Synthetic ranking",
    )


def test_cycles_per_year_helper_ratios_perennial_and_missing():
    paddy = crop_catalog_adapter.to_canonical_crop("Paddy", state="Kerala", district="Palakkad")
    assert paddy is not None
    short_req = paddy.agronomic_requirements.model_copy(
        update={"duration_days": _obs(110, "days"), "is_perennial": False}
    )
    long_req = paddy.agronomic_requirements.model_copy(
        update={"duration_days": _obs(360, "days"), "is_perennial": False}
    )
    assert cycles_per_year(short_req, season="ANNUAL", water_available=True) == 3.0
    assert cycles_per_year(long_req, season="ANNUAL", water_available=True) == 1.0
    assert cycles_per_year(short_req, season="ANNUAL", water_available=False) == 1.0

    coconut = crop_catalog_adapter.to_canonical_crop("Coconut", state="Kerala", district="Palakkad")
    assert coconut is not None
    assert cycles_per_year(coconut, season="ANNUAL", water_available=True) == 1.0

    vegetables = crop_catalog_adapter.to_canonical_crop("Vegetables", state="Kerala", district="Palakkad")
    assert vegetables is not None
    assert cycles_per_year(vegetables, season="ANNUAL", water_available=True) is None


def test_all_season_real_catalog_crops():
    ranking = _synthetic_ranking(
        [{"crop_id": name.lower(), "crop_name": name, "net_return_per_ha": 50000}
         for name in ("Paddy", "Banana")],
        farm_area_ha=1.0,
    )
    plan = farm_allocation_engine.allocate_land(
        farm=_make_farm(season="ALL_SEASON", water_m3=None),
        ranking_response=ranking, run_sensitivity=False,
    )
    assert plan.solver_status == SolverStatus.OPTIMAL
    assert sum(c.allocated_area_ha for c in plan.crop_allocations) <= 1.0001
    assert any(c.active_seasons for c in plan.crop_allocations)


def test_annual_irrigation_cap_limits_three_harvests():
    ranking = _synthetic_ranking(
        [{"crop_id": "short", "crop_name": "Short", "net_return_per_ha": 50000, "water": True}],
        farm_area_ha=1.0,
    )
    plan = farm_allocation_engine.allocate_land(
        farm=_make_farm(water_m3=2000), ranking_response=ranking,
        duration_days_by_crop={"short": 120}, run_sensitivity=False,
    )
    crop = plan.crop_allocations[0]
    assert crop.net_irrigation_requirement_m3_per_ha == 3000
    assert crop.allocated_area_ha == pytest.approx(2 / 3, abs=1e-5)


def test_annualized_objective_prefers_shorter_cycle_by_three_to_one_ratio():
    farm = _make_farm(area_ha=2.0, season="ANNUAL", water_m3=None)
    ranking = _synthetic_ranking(
        [
            {"crop_id": "short_110d", "crop_name": "Short Crop", "net_return_per_ha": 50000.0},
            {"crop_id": "long_360d", "crop_name": "Long Crop", "net_return_per_ha": 50000.0},
        ],
        farm_area_ha=2.0,
    )
    res: FarmAllocationResponse = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        duration_days_by_crop={"short_110d": 110.0, "long_360d": 360.0},
        run_sensitivity=False,
    )
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.objective_basis == "INR_per_ha_per_year"
    by_id = {c.crop_id: c for c in res.crop_allocations}
    assert by_id["short_110d"].cropping_intensity == pytest.approx(3.0)
    assert by_id["short_110d"].cultivation_cost_per_ha_inr == pytest.approx(60000)
    assert cycles_per_year({"duration_days": 110}, "VIRIPPU", True) == 1
    assert by_id["long_360d"].cropping_intensity == pytest.approx(1.0)
    ratio = by_id["short_110d"].expected_net_return_per_ha_inr / by_id["long_360d"].expected_net_return_per_ha_inr
    assert ratio == pytest.approx(3.0, rel=1e-6)
    assert by_id["short_110d"].allocated_area_ha == pytest.approx(2.0, abs=1e-4)
    assert by_id["long_360d"].allocated_area_ha == pytest.approx(0.0, abs=1e-4)
    assert res.objective_value_inr == pytest.approx(300000.0, abs=1.0)


def test_season_indexed_land_constraint_allows_sequential_rejects_simultaneous():
    farm = _make_farm(area_ha=1.0, season="ANNUAL", water_m3=None)

    # 1) Simultaneous overlap in KHARIF: combined allocation must stay <= 1.0 ha
    ranking_sim = _synthetic_ranking(
        [
            {"crop_id": "crop_x", "crop_name": "Crop X", "net_return_per_ha": 60000.0},
            {"crop_id": "crop_y", "crop_name": "Crop Y", "net_return_per_ha": 40000.0},
        ],
        farm_area_ha=1.0,
    )
    res_sim = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking_sim,
        duration_days_by_crop={"crop_x": 120.0, "crop_y": 120.0},
        active_seasons_by_crop={"crop_x": ["KHARIF"], "crop_y": ["KHARIF"]},
        run_sensitivity=False,
    )
    assert res_sim.solver_status == SolverStatus.OPTIMAL
    assert sum(c.allocated_area_ha for c in res_sim.crop_allocations) <= 1.0 + 1e-4
    assert res_sim.season_land_usage_ha.get("KHARIF", 0.0) <= 1.0 + 1e-4

    # 2) Post-solve validator independently rejects a plan putting 2 simultaneous crops on 1.0 ha
    bad_sim = validate_allocation_solution(
        crop_allocations=[
            CropAllocationItem(
                crop_id="crop_x",
                crop_name="Crop X",
                canonical_market_name="Crop X",
                feasibility_status="FEASIBLE",
                allocated_area_ha=1.0,
                allocated_pct_of_farm=100.0,
                applied_min_area_ha=0.0,
                applied_max_area_ha=1.0,
                active_seasons=["KHARIF"],
                expected_net_return_per_ha_inr=180000.0,
                expected_total_net_return_inr=180000.0,
                cultivation_cost_per_ha_inr=20000.0,
                total_cultivation_cost_inr=20000.0,
                forecast_status="VALIDATED",
                allocation_explanation="Bad simultaneous overlap",
            ),
            CropAllocationItem(
                crop_id="crop_y",
                crop_name="Crop Y",
                canonical_market_name="Crop Y",
                feasibility_status="FEASIBLE",
                allocated_area_ha=1.0,
                allocated_pct_of_farm=100.0,
                applied_min_area_ha=0.0,
                applied_max_area_ha=1.0,
                active_seasons=["KHARIF"],
                expected_net_return_per_ha_inr=120000.0,
                expected_total_net_return_inr=120000.0,
                cultivation_cost_per_ha_inr=20000.0,
                total_cultivation_cost_inr=20000.0,
                forecast_status="VALIDATED",
                allocation_explanation="Bad simultaneous overlap",
            ),
        ],
        excluded_crops=[],
        conditional_crops_separated=[],
        farm_area_ha=1.0,
        available_budget_inr=50000.0,
        available_water_m3=2000.0,
        solver_reported_objective_inr=300000.0,
    )
    assert bad_sim.is_valid is False
    assert any("KHARIF" in v for v in bad_sim.violations)

    # 3) Sequential non-overlapping seasons (KHARIF + RABI): each gets 1.0 ha on the same 1.0 ha farm
    res_seq = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking_sim,
        duration_days_by_crop={"crop_x": 120.0, "crop_y": 120.0},
        active_seasons_by_crop={"crop_x": ["KHARIF"], "crop_y": ["RABI"]},
        run_sensitivity=False,
    )
    assert res_seq.solver_status == SolverStatus.OPTIMAL
    assert res_seq.independent_validation is not None
    assert res_seq.independent_validation.is_valid is True
    assert res_seq.season_land_usage_ha == {"KHARIF": 1.0, "RABI": 1.0}
    overlap = farm_allocation_engine.allocate_land(
        farm=farm, ranking_response=ranking_sim,
        duration_days_by_crop={"crop_x": 365, "crop_y": 120},
        active_seasons_by_crop={"crop_x": ["KHARIF"], "crop_y": ["RABI"]},
        run_sensitivity=False,
    )
    assert sum(item.allocated_area_ha for item in overlap.crop_allocations) <= 1.0001
    assert res_seq.allocated_area_ha == pytest.approx(1.0, abs=1e-4)
    assert res_seq.unused_area_ha == pytest.approx(0.0, abs=1e-4)


def test_missing_duration_crop_is_excluded_without_implicit_x1_assumption():
    farm = _make_farm(area_ha=1.0, season="ANNUAL", water_m3=None)
    ranking = _synthetic_ranking(
        [
            {"crop_id": "vegetables", "crop_name": "Vegetables", "net_return_per_ha": 90000.0},
            {"crop_id": "unknown_dur_crop", "crop_name": "Mystery Crop", "net_return_per_ha": 70000.0},
            {"crop_id": "valid_crop", "crop_name": "Valid Crop", "net_return_per_ha": 50000.0},
        ],
        farm_area_ha=1.0,
    )
    res = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        duration_days_by_crop={"valid_crop": 120.0, "unknown_dur_crop": None},
        annualize_by_duration=True,
        run_sensitivity=False,
    )
    assert res.solver_status == SolverStatus.OPTIMAL
    excluded_ids = {ex.crop_id: ex for ex in res.excluded_crops}
    assert "vegetables" in excluded_ids
    assert excluded_ids["vegetables"].exclusion_category == "MISSING_DURATION"
    assert "unknown_dur_crop" in excluded_ids
    assert excluded_ids["unknown_dur_crop"].exclusion_category == "MISSING_DURATION"
    allocated_ids = {item.crop_id for item in res.crop_allocations}
    assert allocated_ids == {"valid_crop"}
