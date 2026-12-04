"""Deterministic Scenario Sensitivity Analysis for LP/MILP Farm Land Allocation (Milestone 4).

Re-solves the LP/MILP allocation engine across verified resource variations and actual
financial scenarios without inventing probability distributions or omitting uncertainty warnings.
"""

from typing import Any, Callable, Dict, List, Optional, Sequence, Union

from app.intelligence.decision.allocation_models import (
    AllocationSensitivityReport,
    AllocationSensitivityResult,
    ResourceLimitSpec,
    SolverStatus,
)


def _scale_limit(limit: Union[float, ResourceLimitSpec], factor: float) -> Union[float, ResourceLimitSpec]:
    if isinstance(limit, ResourceLimitSpec):
        return limit.model_copy(update={"value": round(limit.value * factor, 4)})
    return round(float(limit) * factor, 4)


def run_allocation_sensitivity(
    *,
    candidates: Sequence[Any],
    farm_area_ha: float,
    budget_limit_inr: Optional[Union[float, ResourceLimitSpec]],
    water_limit_m3: Optional[Union[float, ResourceLimitSpec]],
    baseline_status: SolverStatus,
    baseline_allocations_ha: Dict[str, float],
    baseline_objective_inr: Optional[float],
    solve_fn: Callable[..., Any],
) -> AllocationSensitivityReport:
    """Recomputes optimization across valid constraint and return scenarios."""
    if not candidates or baseline_status in (
        SolverStatus.INSUFFICIENT_DATA,
        SolverStatus.SOLVER_ERROR,
        SolverStatus.UNBOUNDED,
    ):
        return AllocationSensitivityReport(
            baseline_objective_inr=baseline_objective_inr,
            scenario_count=0,
            scenarios=[],
            omitted_scenarios=[
                f"All sensitivity scenarios skipped because baseline solver status is {baseline_status.value}."
            ],
        )

    omitted: List[str] = []
    scenarios_to_run: List[Dict[str, Any]] = [
        {
            "name": "baseline",
            "description": "Baseline verified expected-return LP/MILP optimization.",
            "budget": budget_limit_inr,
            "water": water_limit_m3,
            "return_overrides": None,
            "warnings": [],
        }
    ]

    # 1. Validated conservative financial scenario (only if all candidates have conservative scenarios)
    if all(c.conservative_return_per_ha_inr is not None for c in candidates):
        scenarios_to_run.append({
            "name": "conservative_financial_scenarios",
            "description": "Re-solved using FinancialDecisionService conservative downside net returns per hectare.",
            "budget": budget_limit_inr,
            "water": water_limit_m3,
            "return_overrides": {c.crop_id: float(c.conservative_return_per_ha_inr) for c in candidates},
            "warnings": ["Discrete historical/forecast downside scenario, not a probability or guaranteed floor."],
        })
    else:
        omitted.append(
            "conservative_financial_scenarios omitted: one or more eligible crops lack validated multi-date conservative financial scenarios."
        )

    # 2. Budget variations (strictly gated on configured & enforced budget)
    b_val = budget_limit_inr.value if isinstance(budget_limit_inr, ResourceLimitSpec) else budget_limit_inr
    if budget_limit_inr is not None and b_val is not None and b_val > 0:
        scenarios_to_run.append({
            "name": "budget_minus_15pct",
            "description": "Verified capital budget reduced by 15%.",
            "budget": _scale_limit(budget_limit_inr, 0.85),
            "water": water_limit_m3,
            "return_overrides": None,
            "warnings": [],
        })
        scenarios_to_run.append({
            "name": "budget_plus_15pct",
            "description": "Verified capital budget expanded by 15%.",
            "budget": _scale_limit(budget_limit_inr, 1.15),
            "water": water_limit_m3,
            "return_overrides": None,
            "warnings": [],
        })
    else:
        omitted.append("budget_minus_15pct / budget_plus_15pct omitted: financial budget constraint not configured.")

    # 3. Water availability variations (strictly gated on verified water constraint)
    w_val = water_limit_m3.value if isinstance(water_limit_m3, ResourceLimitSpec) else water_limit_m3
    if water_limit_m3 is not None and w_val is not None and w_val > 0:
        scenarios_to_run.append({
            "name": "water_minus_15pct",
            "description": "Verified irrigation water supply reduced by 15%.",
            "budget": budget_limit_inr,
            "water": _scale_limit(water_limit_m3, 0.85),
            "return_overrides": None,
            "warnings": [],
        })
        scenarios_to_run.append({
            "name": "water_plus_15pct",
            "description": "Verified irrigation water supply expanded by 15%.",
            "budget": budget_limit_inr,
            "water": _scale_limit(water_limit_m3, 1.15),
            "return_overrides": None,
            "warnings": [],
        })
    else:
        omitted.append("water_minus_15pct / water_plus_15pct omitted: verified irrigation water constraint unavailable.")

    # 4. Expected return sensitivity (-10% / +10% across actual available return estimates)
    scenarios_to_run.append({
        "name": "expected_return_minus_10pct",
        "description": "All expected net returns shifted down by 10% of magnitude.",
        "budget": budget_limit_inr,
        "water": water_limit_m3,
        "return_overrides": {
            c.crop_id: float(c.expected_return_per_ha_inr) - 0.10 * abs(float(c.expected_return_per_ha_inr))
            for c in candidates
        },
        "warnings": [],
    })
    scenarios_to_run.append({
        "name": "expected_return_plus_10pct",
        "description": "All expected net returns shifted up by 10% of magnitude.",
        "budget": budget_limit_inr,
        "water": water_limit_m3,
        "return_overrides": {
            c.crop_id: float(c.expected_return_per_ha_inr) + 0.10 * abs(float(c.expected_return_per_ha_inr))
            for c in candidates
        },
        "warnings": [],
    })

    results: List[AllocationSensitivityResult] = []
    for spec in scenarios_to_run:
        scen_cands = []
        for c in candidates:
            r_val = (
                spec["return_overrides"][c.crop_id]
                if spec["return_overrides"] is not None
                else float(c.expected_return_per_ha_inr)
            )
            scen_cands.append(c.with_return(r_val))

        solved = solve_fn(
            candidates=scen_cands,
            farm_area_ha=farm_area_ha,
            budget_limit_inr=spec["budget"],
            water_limit_m3=spec["water"],
        )

        alloc_map: Dict[str, float] = {}
        area_deltas: Dict[str, float] = {}
        if solved.x_by_crop is not None:
            for c in candidates:
                new_x = round(float(solved.x_by_crop.get(c.crop_id, 0.0)), 6)
                base_x = float(baseline_allocations_ha.get(c.crop_id, 0.0))
                alloc_map[c.crop_id] = new_x
                area_deltas[c.crop_id] = round(new_x - base_x, 6)
            total_alloc = round(sum(alloc_map.values()), 6)
            unused = round(max(0.0, farm_area_ha - total_alloc), 6)
            obj_val = round(float(solved.objective_inr), 2) if solved.objective_inr is not None else None
            obj_delta = (
                round(obj_val - baseline_objective_inr, 2)
                if obj_val is not None and baseline_objective_inr is not None
                else None
            )
        else:
            total_alloc = 0.0
            unused = round(farm_area_ha, 6)
            obj_val = None
            obj_delta = None

        sc_warnings = list(spec["warnings"])
        if solved.status not in (SolverStatus.OPTIMAL, SolverStatus.FEASIBLE):
            sc_warnings.append(f"Scenario solver ended with status {solved.status.value}: {solved.message}")
        elif solved.status == SolverStatus.FEASIBLE:
            sc_warnings.append("Scenario solver reached time/iteration limit at suboptimal feasible incumbent.")

        results.append(AllocationSensitivityResult(
            scenario_name=spec["name"],
            description=spec["description"],
            solver_status=solved.status,
            farm_area_ha=round(farm_area_ha, 6),
            allocated_area_ha=total_alloc,
            unused_area_ha=unused,
            expected_net_return_inr=obj_val,
            allocations_by_crop_ha=alloc_map,
            area_changes_from_baseline_ha=area_deltas,
            objective_delta_inr=obj_delta,
            warnings=sc_warnings,
        ))

    return AllocationSensitivityReport(
        baseline_objective_inr=round(baseline_objective_inr, 2) if baseline_objective_inr is not None else None,
        scenario_count=len(results),
        scenarios=results,
        omitted_scenarios=omitted,
    )
