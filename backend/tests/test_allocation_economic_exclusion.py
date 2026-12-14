"""Acceptance tests for Task 3: Non-Positive Margin Exclusion & Minimum Viable Area MILP/Validation."""

from typing import Any, Dict, List

import pytest

from app.intelligence.decision.allocation import farm_allocation_engine
from app.intelligence.decision.allocation_models import (
    CropAllocationItem,
    CropAreaBound,
    SolverMethod,
    SolverStatus,
)
from app.intelligence.decision.allocation_validation import validate_allocation_solution
from app.intelligence.decision.models import (
    CropFeasibilityResult,
    FarmProfileSpec,
    FeasibilityStatus,
    LandAvailability,
    MissingDataStatus,
    ProvenanceObservation,
    WaterAvailability,
)
from app.intelligence.decision.ranking_models import (
    CropRankingResponse,
    FinancialSummarySnapshot,
    MCDAWeightConfig,
    RankedCropRecommendation,
    RiskAssessmentBreakdown,
)


def _obs(val: Any, unit: str, source: str = "test-suite") -> ProvenanceObservation:
    return ProvenanceObservation(
        value=val,
        unit=unit,
        source=source,
        missing_status=MissingDataStatus.AVAILABLE,
    )


def _make_farm(area_ha: float = 1.0, season: str = "VIRIPPU") -> FarmProfileSpec:
    return FarmProfileSpec(
        district="Palakkad",
        state="Kerala",
        season=season,
        land=LandAvailability(total_available_ha=_obs(area_ha, "ha")),
        water=WaterAvailability(irrigation_available=_obs(True, "bool")),
    )


def _synthetic_ranking(specs: List[Dict[str, Any]], farm_area_ha: float = 1.0) -> CropRankingResponse:
    recs: List[RankedCropRecommendation] = []
    for idx, sp in enumerate(specs, start=1):
        cid = sp["crop_id"]
        cname = sp["crop_name"]
        net_per_ha = float(sp["net_return_per_ha"])
        cost_per_ha = float(sp.get("cost_per_ha", 25000.0))
        feas = CropFeasibilityResult(
            crop_id=cid,
            crop_name=cname,
            status=FeasibilityStatus.FEASIBLE,
            region_verification="VERIFIED",
            region="Kerala (Palakkad)",
            suitable_seasons=["VIRIPPU"],
            reasons=["Eligible"],
        )
        recs.append(
            RankedCropRecommendation(
                crop_id=cid,
                crop_name=cname,
                canonical_market_name=cname,
                feasibility_status=FeasibilityStatus.FEASIBLE,
                recommendation_tier="PRIMARY_RANKED",
                priority_rank=idx,
                total_score=75.0,
                observed_weighted_sum=75.0,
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


def test_negative_and_zero_margin_crops_are_hard_excluded_with_reason():
    farm = _make_farm(area_ha=2.0)
    ranking = _synthetic_ranking(
        [
            {"crop_id": "loss_crop", "crop_name": "Loss Maker", "net_return_per_ha": -15000.0},
            {"crop_id": "breakeven_crop", "crop_name": "Zero Margin", "net_return_per_ha": 0.0},
            {"crop_id": "profit_crop", "crop_name": "Profitable Crop", "net_return_per_ha": 45000.0},
        ],
        farm_area_ha=2.0,
    )
    res = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        run_sensitivity=False,
    )
    assert res.solver_status == SolverStatus.OPTIMAL
    excluded_by_id = {e.crop_id: e for e in res.excluded_crops}
    assert "loss_crop" in excluded_by_id
    assert "breakeven_crop" in excluded_by_id
    assert excluded_by_id["loss_crop"].exclusion_category == "NON_POSITIVE_MARGIN"
    assert excluded_by_id["breakeven_crop"].exclusion_category == "NON_POSITIVE_MARGIN"
    assert "not positive" in excluded_by_id["loss_crop"].reasons[0].lower()

    alloc_ids = {item.crop_id for item in res.crop_allocations}
    assert alloc_ids == {"profit_crop"}
    assert res.crop_allocations[0].allocated_area_ha == pytest.approx(2.0, abs=1e-4)


def test_recommended_min_area_is_display_only_and_unknown_min_viable_is_never_defaulted():
    # Paddy catalog has recommended_min_area_ha=0.10 ha (advisory), min_viable_area_ha=UNVERIFIED (None).
    # A 0.05 ha farm must NOT fail infeasibility because advisory display minimum != biological floor.
    farm = _make_farm(area_ha=0.05)
    ranking = _synthetic_ranking(
        [{"crop_id": "paddy", "crop_name": "Paddy", "net_return_per_ha": 40000.0}],
        farm_area_ha=0.05,
    )
    res = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        duration_days_by_crop={"paddy": 120.0},
        run_sensitivity=False,
    )
    assert res.solver_status == SolverStatus.OPTIMAL
    item = res.crop_allocations[0]
    assert item.allocated_area_ha == pytest.approx(0.05, abs=1e-4)
    assert item.applied_min_area_ha == 0.0
    assert item.recommended_min_area_display_ha == pytest.approx(0.10)

    # When strict minimum viable area enforcement is requested and unknown, exclude cleanly without inventing a value.
    res_strict = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        duration_days_by_crop={"paddy": 120.0},
        require_min_viable_area=True,
        run_sensitivity=False,
    )
    assert res_strict.solver_status == SolverStatus.INSUFFICIENT_DATA
    assert any(e.exclusion_category == "MISSING_MIN_VIABLE_AREA" for e in res_strict.excluded_crops)


def test_min_viable_area_triggers_milp_and_post_solve_validator_catches_violations():
    farm = _make_farm(area_ha=1.0)
    ranking = _synthetic_ranking(
        [
            {"crop_id": "crop_a", "crop_name": "Crop A", "net_return_per_ha": 60000.0},
            {"crop_id": "crop_b", "crop_name": "Crop B", "net_return_per_ha": 40000.0},
        ],
        farm_area_ha=1.0,
    )
    res = farm_allocation_engine.allocate_land(
        farm=farm,
        ranking_response=ranking,
        crop_bounds={
            "crop_a": CropAreaBound(min_area_ha=0.75, must_plant=False, source="Farm trial floor"),
            "crop_b": CropAreaBound(min_area_ha=0.40, must_plant=False, source="Farm trial floor"),
        },
        run_sensitivity=False,
    )
    assert res.solver_status == SolverStatus.OPTIMAL
    assert res.solver_method == SolverMethod.HIGHS_MILP
    assert res.uses_binary_variables is True
    assert res.independent_validation is not None
    assert res.independent_validation.is_valid is True

    by_id = {c.crop_id: c for c in res.crop_allocations}
    # Since 0.75 + 0.40 > 1.0, MILP chooses Crop A (1.0 ha) and sets Crop B strictly to 0.0 ha (y=0)
    assert by_id["crop_a"].allocated_area_ha == pytest.approx(1.0, abs=1e-4)
    assert by_id["crop_b"].allocated_area_ha == pytest.approx(0.0, abs=1e-4)
    assert by_id["crop_b"].selected_binary_y == 0

    # Post-solve validator rejects sub-minimum allocation (x=0.2 < min=0.5) AND negative net margin allocation
    bad_val = validate_allocation_solution(
        crop_allocations=[
            CropAllocationItem(
                crop_id="crop_submin",
                crop_name="SubMin Crop",
                canonical_market_name="SubMin Crop",
                feasibility_status="FEASIBLE",
                allocated_area_ha=0.2,
                allocated_pct_of_farm=20.0,
                selected_binary_y=None,
                must_plant=False,
                applied_min_area_ha=0.5,
                applied_max_area_ha=1.0,
                expected_net_return_per_ha_inr=-5000.0,
                expected_total_net_return_inr=-1000.0,
                cultivation_cost_per_ha_inr=20000.0,
                total_cultivation_cost_inr=4000.0,
                forecast_status="VALIDATED",
                allocation_explanation="Tampered solution",
            )
        ],
        excluded_crops=[],
        conditional_crops_separated=[],
        farm_area_ha=1.0,
        available_budget_inr=None,
        available_water_m3=None,
        solver_reported_objective_inr=-1000.0,
    )
    assert bad_val.is_valid is False
    assert any("negative" in v.lower() or "non-positive" in v.lower() for v in bad_val.violations)
    assert any("minimum viable area" in v.lower() for v in bad_val.violations)
