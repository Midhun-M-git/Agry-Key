"""Independent Post-Solve Constraint & Objective Validator (Milestone 4).

Never relies solely on the HiGHS solver exit status: independently recomputes
land, budget, water, per-crop min/max bounds, binary selection integrity,
feasibility eligibility, and objective return directly from decision variables x_i.
"""

from typing import List, Optional, Sequence, Union

from app.intelligence.decision.allocation_models import (
    AREA_SOLVER_TOLERANCE,
    CONSTRAINT_SOLVER_TOLERANCE,
    CropAllocationItem,
    ExcludedAllocationCrop,
    IndependentConstraintCheck,
    IndependentValidationReport,
    ResourceLimitSpec,
)
from app.intelligence.decision.models import FeasibilityStatus


def seasonal_rotation(items):
    """Allow reuse only for short, single-cycle crops in one known calendar.

    Without specific planting dates reserve the whole footprint for longer
    crops and mixed calendars. Season aliases alone cannot prove succession.
    """
    calendars = ({"KHARIF", "RABI"}, {"VIRIPPU", "MUNDAKAN", "PUNCHA"})
    labels = {s.strip().upper() for item in items for s in item.active_seasons}
    return bool(items) and any(labels <= calendar for calendar in calendars) and all(
        item.active_seasons and item.duration_days and 0 < item.duration_days <= 120
        and item.cropping_intensity == 1 for item in items
    )


def _coerce_limit(
    limit: Optional[Union[float, ResourceLimitSpec]],
    *,
    unit: str,
) -> Optional[ResourceLimitSpec]:
    if limit is None:
        return None
    if isinstance(limit, ResourceLimitSpec):
        return limit
    return ResourceLimitSpec(scope="total_farm", value=float(limit), unit=unit)


def validate_allocation_solution(
    *,
    crop_allocations: Sequence[CropAllocationItem],
    excluded_crops: Sequence[ExcludedAllocationCrop],
    conditional_crops_separated: Sequence[ExcludedAllocationCrop],
    farm_area_ha: float,
    available_budget_inr: Optional[Union[float, ResourceLimitSpec]],
    available_water_m3: Optional[Union[float, ResourceLimitSpec]],
    solver_reported_objective_inr: Optional[float],
    allow_conditional: bool = False,
    area_tol: float = AREA_SOLVER_TOLERANCE,
    resource_tol: float = CONSTRAINT_SOLVER_TOLERANCE,
) -> IndependentValidationReport:
    """Independently verifies all constraints and objective math against raw x_i values."""
    checks: List[IndependentConstraintCheck] = []
    violations: List[str] = []

    recomputed_area = sum(float(item.allocated_area_ha) for item in crop_allocations)
    recomputed_unused = farm_area_ha - recomputed_area
    recomputed_cost = sum(
        float(item.allocated_area_ha) * float(item.cultivation_cost_per_ha_inr)
        for item in crop_allocations
    )
    recomputed_return = sum(
        float(item.allocated_area_ha) * float(item.expected_net_return_per_ha_inr)
        for item in crop_allocations
    )
    budget_spec = _coerce_limit(available_budget_inr, unit="INR")
    water_spec = _coerce_limit(available_water_m3, unit="m3")

    recomputed_water: Optional[float] = None
    if all(item.net_irrigation_requirement_m3_per_ha is not None for item in crop_allocations) and crop_allocations:
        recomputed_water = sum(
            float(item.allocated_area_ha) * float(item.net_irrigation_requirement_m3_per_ha or 0.0)
            for item in crop_allocations
        )
    elif water_spec is not None and not crop_allocations:
        recomputed_water = 0.0

    # 1. Non-negativity and per-crop bounds / MILP indicator consistency
    for item in crop_allocations:
        x_i = float(item.allocated_area_ha)
        if x_i < -area_tol:
            msg = f"Crop '{item.crop_id}' has negative allocated area {x_i} ha."
            violations.append(msg)
            checks.append(IndependentConstraintCheck(
                check_name=f"non_negativity_{item.crop_id}",
                passed=False,
                enforced=True,
                recomputed_lhs=x_i,
                limit_rhs=0.0,
                unit="ha",
                tolerance=area_tol,
                detail=msg,
            ))

        if item.must_plant and item.selected_binary_y == 0:
            msg = f"Crop '{item.crop_id}' has must_plant=True but selected_binary_y == 0."
            violations.append(msg)
            checks.append(IndependentConstraintCheck(
                check_name=f"must_plant_{item.crop_id}",
                passed=False,
                enforced=True,
                recomputed_lhs=x_i,
                limit_rhs=item.applied_min_area_ha,
                unit="ha",
                tolerance=area_tol,
                detail=msg,
            ))

        if x_i > area_tol and float(item.expected_net_return_per_ha_inr) <= 0.0:
            neg_msg = (
                f"Economic exclusion violated for {item.crop_name}: allocated {x_i:.4f} ha "
                f"despite non-positive expected net return (₹{item.expected_net_return_per_ha_inr:,.2f}/ha)."
            )
            violations.append(neg_msg)
            checks.append(IndependentConstraintCheck(
                check_name=f"positive_margin_{item.crop_id}",
                passed=False,
                enforced=True,
                recomputed_lhs=float(item.expected_net_return_per_ha_inr),
                limit_rhs=0.0,
                unit="INR/ha",
                tolerance=0.0,
                detail=neg_msg,
            ))

        if item.selected_binary_y is not None:
            y_i = item.selected_binary_y
            lo_req = item.applied_min_area_ha * y_i
            hi_req = item.applied_max_area_ha * y_i
            ok_milp = (x_i >= lo_req - area_tol) and (x_i <= hi_req + area_tol)
            detail = (
                f"{item.crop_name}: x={x_i:.4f} ha with binary y={y_i} within [{lo_req:.4f}, {hi_req:.4f}] ha."
                if ok_milp
                else f"MILP bound violation for {item.crop_name}: x={x_i:.4f} ha with y={y_i} outside [{lo_req:.4f}, {hi_req:.4f}] ha."
            )
            if not ok_milp:
                violations.append(detail)
            checks.append(IndependentConstraintCheck(
                check_name=f"milp_bounds_{item.crop_id}",
                passed=ok_milp,
                enforced=True,
                recomputed_lhs=x_i,
                limit_rhs=hi_req,
                unit="ha",
                tolerance=area_tol,
                detail=detail,
            ))
        else:
            if item.must_plant or item.applied_min_area_ha <= 0.0:
                ok_box = (x_i >= item.applied_min_area_ha - area_tol) and (x_i <= item.applied_max_area_ha + area_tol)
            else:
                ok_box = (x_i <= area_tol) or (
                    x_i >= item.applied_min_area_ha - area_tol and x_i <= item.applied_max_area_ha + area_tol
                )
            detail = (
                f"{item.crop_name}: x={x_i:.4f} ha within valid semi-continuous bounds "
                f"(0 or [{item.applied_min_area_ha:.4f}, {item.applied_max_area_ha:.4f}] ha)."
                if ok_box
                else f"Minimum viable area / bound violation for {item.crop_name}: x={x_i:.4f} ha outside 0 or [{item.applied_min_area_ha:.4f}, {item.applied_max_area_ha:.4f}] ha."
            )
            if not ok_box:
                violations.append(detail)
            checks.append(IndependentConstraintCheck(
                check_name=f"area_bounds_{item.crop_id}",
                passed=ok_box,
                enforced=True,
                recomputed_lhs=x_i,
                limit_rhs=item.applied_max_area_ha,
                unit="ha",
                tolerance=area_tol,
                detail=detail,
            ))

    # 2. Land check (season-indexed sequential constraints + total footprint check)
    season_totals: dict[str, float] = {}
    for item in crop_allocations:
        for s in item.active_seasons:
            key = s.strip().upper()
            if key:
                season_totals[key] = season_totals.get(key, 0.0) + float(item.allocated_area_ha)

    season_indexed = seasonal_rotation(crop_allocations)
    if season_totals:
        peak_footprint = max(season_totals.values()) if season_indexed else recomputed_area
        recomputed_unused = farm_area_ha - peak_footprint
        for s_key, s_used in sorted(season_totals.items()):
            s_ok = s_used <= farm_area_ha + area_tol
            s_detail = (
                f"Season {s_key} allocated area {s_used:.4f} ha <= available land {farm_area_ha:.4f} ha."
                if s_ok
                else f"Season {s_key} land constraint violated: {s_used:.4f} ha exceeds available {farm_area_ha:.4f} ha."
            )
            if not s_ok:
                violations.append(s_detail)
            checks.append(IndependentConstraintCheck(
                check_name=f"season_land_{s_key}",
                passed=s_ok,
                enforced=True,
                recomputed_lhs=round(s_used, 6),
                limit_rhs=round(farm_area_ha, 6),
                unit="ha",
                tolerance=area_tol,
                detail=s_detail,
            ))
        land_ok = (peak_footprint <= farm_area_ha + area_tol) and (recomputed_unused >= -area_tol)
        land_detail = (
            f"Peak seasonal footprint {peak_footprint:.4f} ha <= available land {farm_area_ha:.4f} ha "
            f"(gross cropped area {recomputed_area:.4f} ha across seasons)."
            if land_ok
            else f"Seasonal land constraint violated: peak {peak_footprint:.4f} ha exceeds available {farm_area_ha:.4f} ha."
        )
        checks.append(IndependentConstraintCheck(
            check_name="total_available_land",
            passed=land_ok,
            enforced=True,
            recomputed_lhs=round(peak_footprint, 6),
            limit_rhs=round(farm_area_ha, 6),
            unit="ha",
            tolerance=area_tol,
            detail=land_detail,
        ))
    else:
        land_ok = (recomputed_area <= farm_area_ha + area_tol) and (recomputed_unused >= -area_tol)
        land_detail = (
            f"Total allocated area {recomputed_area:.4f} ha <= available land {farm_area_ha:.4f} ha (unused {max(0.0, recomputed_unused):.4f} ha)."
            if land_ok
            else f"Land constraint violated: allocated {recomputed_area:.4f} ha exceeds available {farm_area_ha:.4f} ha."
        )
        if not land_ok:
            violations.append(land_detail)
        checks.append(IndependentConstraintCheck(
            check_name="total_available_land",
            passed=land_ok,
            enforced=True,
            recomputed_lhs=round(recomputed_area, 6),
            limit_rhs=round(farm_area_ha, 6),
            unit="ha",
            tolerance=area_tol,
            detail=land_detail,
        ))

    # 3. Budget constraint check
    if budget_spec is not None:
        effective_budget_limit = (
            budget_spec.value * recomputed_area
            if budget_spec.scope == "per_cultivated_ha"
            else budget_spec.value
        )
        budget_tol = max(resource_tol, 1e-4 * max(1.0, effective_budget_limit))
        budget_ok = recomputed_cost <= effective_budget_limit + budget_tol
        scope_desc = (
            f"per-cultivated-ha allowance ₹{budget_spec.value:,.2f}/ha × {recomputed_area:.4f} ha = ₹{effective_budget_limit:,.2f}"
            if budget_spec.scope == "per_cultivated_ha"
            else f"total farm budget ₹{effective_budget_limit:,.2f}"
        )
        b_detail = (
            f"Recomputed total cost ₹{recomputed_cost:,.2f} <= {scope_desc}."
            if budget_ok
            else f"Budget constraint violated: ₹{recomputed_cost:,.2f} exceeds {scope_desc}."
        )
        if not budget_ok:
            violations.append(b_detail)
        checks.append(IndependentConstraintCheck(
            check_name="financial_budget",
            passed=budget_ok,
            enforced=True,
            recomputed_lhs=round(recomputed_cost, 2),
            limit_rhs=round(effective_budget_limit, 2),
            unit="INR",
            tolerance=budget_tol,
            detail=b_detail,
        ))
    else:
        checks.append(IndependentConstraintCheck(
            check_name="financial_budget",
            passed=True,
            enforced=False,
            recomputed_lhs=round(recomputed_cost, 2),
            limit_rhs=None,
            unit="INR",
            tolerance=resource_tol,
            detail="Financial budget constraint omitted (not configured); cost computed strictly for reporting.",
        ))

    # 4. Water constraint check
    if water_spec is not None:
        effective_water_limit = (
            water_spec.value * recomputed_area
            if water_spec.scope == "per_cultivated_ha"
            else water_spec.value
        )
        water_tol = max(resource_tol, 1e-4 * max(1.0, effective_water_limit))
        if recomputed_water is None and crop_allocations:
            w_ok = False
            w_lhs = 0.0
            w_detail = "Water constraint marked enforced, but one or more allocated crops lack verified net irrigation m3/ha."
        else:
            w_lhs = recomputed_water or 0.0
            w_ok = w_lhs <= effective_water_limit + water_tol
            w_scope_desc = (
                f"per-cultivated-ha allowance {water_spec.value:,.2f} m3/ha × {recomputed_area:.4f} ha = {effective_water_limit:,.2f} m3"
                if water_spec.scope == "per_cultivated_ha"
                else f"verified total farm water {effective_water_limit:,.2f} m3"
            )
            w_detail = (
                f"Recomputed total net irrigation {w_lhs:,.2f} m3 <= {w_scope_desc}."
                if w_ok
                else f"Water constraint violated: {w_lhs:,.2f} m3 exceeds {w_scope_desc}."
            )
        if not w_ok:
            violations.append(w_detail)
        checks.append(IndependentConstraintCheck(
            check_name="irrigation_water",
            passed=w_ok,
            enforced=True,
            recomputed_lhs=round(w_lhs, 2),
            limit_rhs=round(effective_water_limit, 2),
            unit="m3",
            tolerance=water_tol,
            detail=w_detail,
        ))
    else:
        checks.append(IndependentConstraintCheck(
            check_name="irrigation_water",
            passed=True,
            enforced=False,
            recomputed_lhs=round(recomputed_water, 2) if recomputed_water is not None else 0.0,
            limit_rhs=None,
            unit="m3",
            tolerance=resource_tol,
            detail="Water constraint omitted (verified volumetric balance or area denominator unavailable).",
        ))

    # 5. Crop eligibility verification (infeasible/insufficient always 0; conditional separated unless enabled
    #    or explicitly authorized via verified PER_CULTIVATED_HA portfolio blending constraints)
    budget_per_cult_ok = (
        budget_spec is not None
        and budget_spec.scope == "per_cultivated_ha"
        and budget_ok
    )
    water_per_cult_ok = (
        water_spec is not None
        and water_spec.scope == "per_cultivated_ha"
        and w_ok
    )
    elig_ok = True
    elig_issues: List[str] = []
    allowed_statuses = (
        {FeasibilityStatus.FEASIBLE.value, FeasibilityStatus.CONDITIONALLY_FEASIBLE.value}
        if allow_conditional
        else {FeasibilityStatus.FEASIBLE.value}
    )
    for item in crop_allocations:
        is_valid_portfolio_blend = (
            item.portfolio_dependent
            and item.feasibility_status == FeasibilityStatus.CONDITIONALLY_FEASIBLE.value
            and (budget_per_cult_ok or water_per_cult_ok)
        )
        if (
            item.allocated_area_ha > area_tol
            and item.feasibility_status not in allowed_statuses
            and not is_valid_portfolio_blend
        ):
            elig_ok = False
            elig_issues.append(
                f"Crop '{item.crop_id}' has status {item.feasibility_status} and non-zero allocation {item.allocated_area_ha:.4f} ha."
            )
    for ex in list(excluded_crops) + list(conditional_crops_separated):
        if abs(float(ex.allocated_area_ha)) > area_tol:
            elig_ok = False
            elig_issues.append(f"Excluded/separated crop '{ex.crop_id}' leaked non-zero area {ex.allocated_area_ha} ha.")
    if elig_issues:
        violations.extend(elig_issues)
    checks.append(IndependentConstraintCheck(
        check_name="feasibility_eligibility",
        passed=elig_ok,
        enforced=True,
        recomputed_lhs=float(sum(1 for item in crop_allocations if item.allocated_area_ha > area_tol)),
        limit_rhs=float(len(crop_allocations)),
        unit="crops",
        tolerance=0.0,
        detail="All allocated crops satisfy Stage A feasibility gating." if elig_ok else "; ".join(elig_issues),
    ))

    # 6. Objective consistency check
    obj_diff: Optional[float] = None
    if solver_reported_objective_inr is not None:
        obj_diff = round(abs(recomputed_return - solver_reported_objective_inr), 4)
        obj_tol = max(1.0, 1e-4 * max(1.0, abs(recomputed_return)))
        obj_ok = obj_diff <= obj_tol
        obj_detail = (
            f"Recomputed objective ₹{recomputed_return:,.2f} matches solver objective ₹{solver_reported_objective_inr:,.2f} (diff ₹{obj_diff:.4f})."
            if obj_ok
            else f"Objective mismatch: recomputed ₹{recomputed_return:,.2f} vs solver ₹{solver_reported_objective_inr:,.2f} (diff ₹{obj_diff:.2f})."
        )
        if not obj_ok:
            violations.append(obj_detail)
        checks.append(IndependentConstraintCheck(
            check_name="objective_consistency",
            passed=obj_ok,
            enforced=True,
            recomputed_lhs=round(recomputed_return, 2),
            limit_rhs=round(solver_reported_objective_inr, 2),
            unit="INR",
            tolerance=obj_tol,
            detail=obj_detail,
        ))

    return IndependentValidationReport(
        is_valid=(len(violations) == 0),
        tolerance_area_ha=area_tol,
        tolerance_resource=resource_tol,
        recomputed_allocated_area_ha=round(
            peak_footprint if (season_indexed and season_totals) else recomputed_area, 6
        ),
        recomputed_unused_area_ha=round(max(0.0, recomputed_unused) if recomputed_unused >= -area_tol else recomputed_unused, 6),
        recomputed_total_cost_inr=round(recomputed_cost, 2),
        recomputed_total_water_m3=round(recomputed_water, 2) if recomputed_water is not None else None,
        recomputed_expected_net_return_inr=round(recomputed_return, 2),
        solver_reported_objective_inr=round(solver_reported_objective_inr, 2) if solver_reported_objective_inr is not None else None,
        objective_difference_inr=obj_diff,
        checks=checks,
        violations=violations,
    )
