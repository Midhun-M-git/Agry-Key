"""LP/MILP Farm Land Allocation Engine (Milestone 4).

Mathematically optimizes crop area allocations x_i (hectares) using SciPy HiGHS
(linprog for pure LP; milp when optional binary crop selection variables y_i are required),
strictly reusing Milestone 1-3 feasibility gating, FinancialDecisionService estimates,
and MCDA rankings with independent post-solve mathematical validation.
"""

from dataclasses import dataclass, replace
import math
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Union
import numpy as np
from scipy.optimize import Bounds, LinearConstraint, linprog, milp
from sqlalchemy.orm import Session

from app.intelligence.decision.allocation_models import (
    ALLOCATION_ENGINE_VERSION,
    AREA_SOLVER_TOLERANCE,
    AllocationConstraintSummary,
    AllocationScenarioSummary,
    CropAllocationItem,
    CropAreaBound,
    ExcludedAllocationCrop,
    FarmAllocationResponse,
    ResourceLimitSpec,
    SolverMethod,
    SolverStatus,
)
from app.intelligence.decision.allocation_sensitivity import run_allocation_sensitivity
from app.intelligence.decision.allocation_validation import seasonal_rotation, validate_allocation_solution
from app.intelligence.decision.catalog_adapter import CropCatalogAdapter, crop_catalog_adapter
from app.intelligence.decision.models import (
    Crop,
    CropAgronomicRequirements,
    FarmProfileSpec,
    FeasibilityStatus,
    ObservationAreaScope,
)
from app.intelligence.decision.ranking import MCDACropRankingEngine, mcda_crop_ranking_engine
from app.intelligence.decision.ranking_models import (
    CriterionEvidenceStatus,
    CropRankingResponse,
    MCDAWeightConfig,
    RankedCropRecommendation,
)
from app.intelligence.decision.units import (
    UnitConversionError,
    area_to_hectares,
    duration_to_days,
    resolve_water_supply_observation,
)

_PER_HA_WATER_UNITS = {
    "m3/ha",
    "m^3/ha",
    "cubic metre/ha",
    "cubic metres/ha",
    "cubic meter/ha",
    "cubic meters/ha",
    "m3/hectare",
    "cubic metres/hectare",
    "cubic meters/hectare",
}


@dataclass(frozen=True)
class CandidateOptSpec:
    """Internal numeric optimization specification for one eligible crop."""

    crop_id: str
    crop_name: str
    expected_return_per_ha_inr: float
    cost_per_ha_inr: float
    net_irrigation_m3_per_ha: Optional[float]
    min_area_ha: float
    max_area_ha: float
    must_plant: bool
    min_area_basis: Optional[str] = None
    conservative_return_per_ha_inr: Optional[float] = None
    optimistic_return_per_ha_inr: Optional[float] = None
    portfolio_dependent: bool = False
    portfolio_dependency_constraints: tuple[str, ...] = ()
    portfolio_dependency_reasons: tuple[str, ...] = ()
    cropping_intensity: float = 1.0
    cropping_intensity_basis: Optional[str] = None
    per_cycle_return_per_ha_inr: Optional[float] = None
    duration_days: Optional[float] = None
    is_perennial: bool = False
    active_seasons: tuple[str, ...] = ()
    recommended_min_area_display_ha: Optional[float] = None

    def with_return(self, new_return_per_ha_inr: float) -> "CandidateOptSpec":
        return replace(self, expected_return_per_ha_inr=new_return_per_ha_inr)


def cycles_per_year(
    crop: Optional[Union[Crop, CropAgronomicRequirements, Dict[str, Any]]],
    season: Optional[str] = None,
    water_available: Optional[bool] = None,
    *,
    duration_override_days: Optional[float] = None,
) -> Optional[float]:
    """Computes annualized cropping intensity (cycles/year) without fabricating missing durations.

    - Perennials (is_perennial=True) are modelled as 1.0 annual-equivalent occupancy.
    - Missing duration_days (e.g. COMPOSITE_UNSPECIFIED or UNVERIFIED_IN_LITERATURE) returns None
      when no explicit override is supplied, preventing silent x1 assumptions.
    - Rainfed mode (water_available is False) caps sub-annual crops at 1.0 cycle/year.
    """
    req: Optional[CropAgronomicRequirements] = None
    is_perennial = False
    if isinstance(crop, Crop):
        req = crop.agronomic_requirements
        is_perennial = bool(req.is_perennial)
    elif isinstance(crop, CropAgronomicRequirements):
        req = crop
        is_perennial = bool(req.is_perennial)
    elif isinstance(crop, dict):
        is_perennial = bool(crop.get("is_perennial", False))

    if is_perennial:
        return 1.0

    dur_days: Optional[float] = None
    if duration_override_days is not None:
        if not math.isfinite(float(duration_override_days)) or float(duration_override_days) <= 0:
            return None
        dur_days = float(duration_override_days)
    elif req is not None and req.duration_days.is_available and req.duration_days.value is not None:
        dur_days = float(duration_to_days(req.duration_days.value, req.duration_days.unit))
    elif isinstance(crop, dict) and crop.get("duration_days") is not None:
        raw_d = float(crop["duration_days"])
        if math.isfinite(raw_d) and raw_d > 0:
            dur_days = raw_d

    if dur_days is None or dur_days <= 0:
        return None

    # A request for one named planting season funds only that harvest.
    if season and season.strip().upper() not in ("", "ALL", "ALL_SEASON", "ANNUAL"):
        return 1.0
    if water_available is False and dur_days <= 365.0:
        return 1.0

    if dur_days <= 365.0:
        return float(max(1, int(365.0 // dur_days)))
    return round(365.0 / dur_days, 4)


@dataclass(frozen=True)
class LowLevelSolveResult:
    """Raw SciPy HiGHS result wrapper."""

    status: SolverStatus
    method: SolverMethod
    uses_binary: bool
    message: str
    runtime_ms: float
    objective_inr: Optional[float]
    x_by_crop: Optional[Dict[str, float]]
    y_by_crop: Optional[Dict[str, Optional[int]]]
    raw_status_code: Optional[int] = None


def _coerce_resource_limit(
    limit: Optional[Union[float, ResourceLimitSpec]],
    *,
    unit: str,
) -> Optional[ResourceLimitSpec]:
    if limit is None:
        return None
    if isinstance(limit, ResourceLimitSpec):
        return limit
    return ResourceLimitSpec(scope="total_farm", value=float(limit), unit=unit)


def solve_linear_farm_allocation(
    *,
    candidates: Sequence[CandidateOptSpec],
    farm_area_ha: float,
    budget_limit_inr: Optional[Union[float, ResourceLimitSpec]],
    water_limit_m3: Optional[Union[float, ResourceLimitSpec]],
    solver_options: Optional[Dict[str, Any]] = None,
) -> LowLevelSolveResult:
    """Solves the deterministic farm allocation LP or MILP via SciPy HiGHS."""
    start_ts = time.perf_counter()
    if not candidates:
        return LowLevelSolveResult(
            status=SolverStatus.INSUFFICIENT_DATA,
            method=SolverMethod.NOT_INVOKED,
            uses_binary=False,
            message="No eligible candidates available for optimization.",
            runtime_ms=0.0,
            objective_inr=None,
            x_by_crop=None,
            y_by_crop=None,
        )

    ordered = sorted(candidates, key=lambda c: c.crop_id)
    n = len(ordered)
    binary_indices = [i for i, c in enumerate(ordered) if c.min_area_ha > 0.0 and not c.must_plant]
    uses_binary = len(binary_indices) > 0

    for c in ordered:
        if c.min_area_ha > c.max_area_ha + AREA_SOLVER_TOLERANCE:
            return LowLevelSolveResult(
                status=SolverStatus.INFEASIBLE,
                method=SolverMethod.NOT_INVOKED,
                uses_binary=uses_binary,
                message=f"Contradictory area bounds for '{c.crop_id}': min_area_ha ({c.min_area_ha}) > max_area_ha ({c.max_area_ha}).",
                runtime_ms=round((time.perf_counter() - start_ts) * 1000.0, 3),
                objective_inr=None,
                x_by_crop=None,
                y_by_crop=None,
            )

    budget_spec = _coerce_resource_limit(budget_limit_inr, unit="INR")
    water_spec = _coerce_resource_limit(water_limit_m3, unit="m3")
    season_indexed = seasonal_rotation(ordered)
    season_rows: Dict[str, List[int]] = {}
    if season_indexed:
        for i, c in enumerate(ordered):
            for raw_s in c.active_seasons:
                key = str(raw_s).strip().upper()
                if key:
                    season_rows.setdefault(key, []).append(i)

    try:
        if not uses_binary:
            c_vec = np.array([-float(c.expected_return_per_ha_inr) for c in ordered], dtype=float)
            A_rows: List[List[float]] = []
            b_vals: List[float] = []
            if math.isfinite(float(farm_area_ha)):
                if season_indexed and season_rows:
                    for s_key in sorted(season_rows):
                        row = [0.0] * n
                        for idx in season_rows[s_key]:
                            row[idx] = 1.0
                        A_rows.append(row)
                        b_vals.append(float(farm_area_ha))
                else:
                    A_rows.append([1.0] * n)
                    b_vals.append(float(farm_area_ha))

            if budget_spec is not None:
                if budget_spec.scope == "per_cultivated_ha":
                    A_rows.append([float(c.cost_per_ha_inr) - float(budget_spec.value) for c in ordered])
                    b_vals.append(0.0)
                else:
                    A_rows.append([float(c.cost_per_ha_inr) for c in ordered])
                    b_vals.append(float(budget_spec.value))
            if water_spec is not None:
                if water_spec.scope == "per_cultivated_ha":
                    A_rows.append([float(c.net_irrigation_m3_per_ha or 0.0) - float(water_spec.value) for c in ordered])
                    b_vals.append(0.0)
                else:
                    A_rows.append([float(c.net_irrigation_m3_per_ha or 0.0) for c in ordered])
                    b_vals.append(float(water_spec.value))

            bounds = [
                (
                    min(float(c.min_area_ha), float(c.max_area_ha)) if c.must_plant else 0.0,
                    float(c.max_area_ha),
                )
                for c in ordered
            ]

            res = linprog(
                c=c_vec,
                A_ub=np.array(A_rows, dtype=float) if A_rows else None,
                b_ub=np.array(b_vals, dtype=float) if b_vals else None,
                bounds=bounds,
                method="highs",
                options=solver_options,
            )
            elapsed_ms = round((time.perf_counter() - start_ts) * 1000.0, 3)
            raw_code = int(getattr(res, "status", 4))
            has_finite_primal = res.x is not None and bool(np.all(np.isfinite(res.x)))
            status = _map_highs_status(raw_code, has_primal=has_finite_primal)
            if status in (SolverStatus.OPTIMAL, SolverStatus.FEASIBLE) and has_finite_primal:
                x_map = {
                    ordered[i].crop_id: _clean_float(float(res.x[i]))
                    for i in range(n)
                }
                y_map = {ordered[i].crop_id: None for i in range(n)}
                obj = round(-float(res.fun), 4) if res.fun is not None and math.isfinite(float(res.fun)) else round(
                    sum(x_map[c.crop_id] * c.expected_return_per_ha_inr for c in ordered), 4
                )
                return LowLevelSolveResult(
                    status=status,
                    method=SolverMethod.HIGHS_LP,
                    uses_binary=False,
                    message=str(getattr(res, "message", "")),
                    runtime_ms=elapsed_ms,
                    objective_inr=obj,
                    x_by_crop=x_map,
                    y_by_crop=y_map,
                    raw_status_code=raw_code,
                )
            return LowLevelSolveResult(
                status=status,
                method=SolverMethod.HIGHS_LP,
                uses_binary=False,
                message=str(getattr(res, "message", "Solver did not converge.")),
                runtime_ms=elapsed_ms,
                objective_inr=None,
                x_by_crop=None,
                y_by_crop=None,
                raw_status_code=raw_code,
            )

        # Semi-continuous MILP: variables [x_0..x_{n-1}, y_0..y_{m-1}]
        m = len(binary_indices)
        total_vars = n + m
        c_vec = np.zeros(total_vars, dtype=float)
        integrality = np.zeros(total_vars, dtype=int)
        lb = np.zeros(total_vars, dtype=float)
        ub = np.zeros(total_vars, dtype=float)

        for i, c in enumerate(ordered):
            c_vec[i] = -float(c.expected_return_per_ha_inr)
            lb[i] = min(float(c.min_area_ha), float(c.max_area_ha)) if c.must_plant else 0.0
            ub[i] = float(c.max_area_ha)

        for k in range(m):
            integrality[n + k] = 1
            lb[n + k] = 0.0
            ub[n + k] = 1.0

        A_rows: List[List[float]] = []
        lb_c: List[float] = []
        ub_c: List[float] = []

        # Land constraints (season-indexed when all candidates define active_seasons, otherwise single footprint cap)
        if season_indexed and season_rows:
            for s_key in sorted(season_rows):
                s_row = [0.0] * total_vars
                for idx in season_rows[s_key]:
                    s_row[idx] = 1.0
                A_rows.append(s_row)
                lb_c.append(-np.inf)
                ub_c.append(float(farm_area_ha))
        else:
            land_row = [1.0] * n + [0.0] * m
            A_rows.append(land_row)
            lb_c.append(-np.inf)
            ub_c.append(float(farm_area_ha))

        if budget_spec is not None:
            if budget_spec.scope == "per_cultivated_ha":
                A_rows.append([float(c.cost_per_ha_inr) - float(budget_spec.value) for c in ordered] + [0.0] * m)
                lb_c.append(-np.inf)
                ub_c.append(0.0)
            else:
                A_rows.append([float(c.cost_per_ha_inr) for c in ordered] + [0.0] * m)
                lb_c.append(-np.inf)
                ub_c.append(float(budget_spec.value))

        if water_spec is not None:
            if water_spec.scope == "per_cultivated_ha":
                A_rows.append([float(c.net_irrigation_m3_per_ha or 0.0) - float(water_spec.value) for c in ordered] + [0.0] * m)
                lb_c.append(-np.inf)
                ub_c.append(0.0)
            else:
                A_rows.append([float(c.net_irrigation_m3_per_ha or 0.0) for c in ordered] + [0.0] * m)
                lb_c.append(-np.inf)
                ub_c.append(float(water_spec.value))

        # Linking constraints for semi-continuous variables: m_i * y_i <= x_i <= M_i * y_i
        for k, idx in enumerate(binary_indices):
            c = ordered[idx]
            # 1) -x_i + m_i * y_k <= 0  ->  x_i >= m_i * y_k
            row_min = [0.0] * total_vars
            row_min[idx] = -1.0
            row_min[n + k] = float(c.min_area_ha)
            A_rows.append(row_min)
            lb_c.append(-np.inf)
            ub_c.append(0.0)

            # 2) x_i - M_i * y_k <= 0  ->  x_i <= M_i * y_k
            row_max = [0.0] * total_vars
            row_max[idx] = 1.0
            row_max[n + k] = -float(c.max_area_ha)
            A_rows.append(row_max)
            lb_c.append(-np.inf)
            ub_c.append(0.0)

        res = milp(
            c=c_vec,
            integrality=integrality,
            bounds=Bounds(lb, ub),
            constraints=LinearConstraint(np.array(A_rows, dtype=float), np.array(lb_c, dtype=float), np.array(ub_c, dtype=float)),
            options=solver_options,
        )
        elapsed_ms = round((time.perf_counter() - start_ts) * 1000.0, 3)
        raw_code = int(getattr(res, "status", 4))
        has_finite_primal = res.x is not None and bool(np.all(np.isfinite(res.x)))
        status = _map_highs_status(raw_code, has_primal=has_finite_primal)
        if status in (SolverStatus.OPTIMAL, SolverStatus.FEASIBLE) and has_finite_primal:
            x_map: Dict[str, float] = {}
            y_map: Dict[str, Optional[int]] = {}
            bin_lookup = {idx: k for k, idx in enumerate(binary_indices)}
            for i, c in enumerate(ordered):
                x_val = _clean_float(float(res.x[i]))
                if i in bin_lookup:
                    k = bin_lookup[i]
                    y_raw = float(res.x[n + k])
                    if abs(y_raw - round(y_raw)) > 1e-4:
                        non_int_status = SolverStatus.TIME_LIMIT if raw_code == 1 else SolverStatus.SOLVER_ERROR
                        return LowLevelSolveResult(
                            status=non_int_status,
                            method=SolverMethod.HIGHS_MILP,
                            uses_binary=True,
                            message=f"MILP binary variable y for '{c.crop_id}' is non-integer ({y_raw:.6f}); rejecting fractional incumbent.",
                            runtime_ms=elapsed_ms,
                            objective_inr=None,
                            x_by_crop=None,
                            y_by_crop=None,
                            raw_status_code=raw_code,
                        )
                    y_int = int(round(y_raw))
                    if y_int == 0:
                        x_val = 0.0
                    y_map[c.crop_id] = y_int
                else:
                    y_map[c.crop_id] = None
                x_map[c.crop_id] = x_val
            obj = round(-float(res.fun), 4) if res.fun is not None and math.isfinite(float(res.fun)) else round(
                sum(x_map[c.crop_id] * c.expected_return_per_ha_inr for c in ordered), 4
            )
            return LowLevelSolveResult(
                status=status,
                method=SolverMethod.HIGHS_MILP,
                uses_binary=True,
                message=str(getattr(res, "message", "")),
                runtime_ms=elapsed_ms,
                objective_inr=obj,
                x_by_crop=x_map,
                y_by_crop=y_map,
                raw_status_code=raw_code,
            )
        return LowLevelSolveResult(
            status=status,
            method=SolverMethod.HIGHS_MILP,
            uses_binary=True,
            message=str(getattr(res, "message", "MILP solver did not converge.")),
            runtime_ms=elapsed_ms,
            objective_inr=None,
            x_by_crop=None,
            y_by_crop=None,
            raw_status_code=raw_code,
        )
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - start_ts) * 1000.0, 3)
        return LowLevelSolveResult(
            status=SolverStatus.SOLVER_ERROR,
            method=SolverMethod.HIGHS_MILP if uses_binary else SolverMethod.HIGHS_LP,
            uses_binary=uses_binary,
            message=f"HiGHS solver exception: {exc}",
            runtime_ms=elapsed_ms,
            objective_inr=None,
            x_by_crop=None,
            y_by_crop=None,
        )


def _clean_float(val: float) -> float:
    if abs(val) <= 1e-9:
        return 0.0
    return round(val, 6)


def _map_highs_status(code: int, *, has_primal: bool) -> SolverStatus:
    """Maps SciPy linprog/milp integer exit codes strictly without promoting non-optimal incumbents."""
    if code == 0:
        return SolverStatus.OPTIMAL if has_primal else SolverStatus.SOLVER_ERROR
    if code == 1:
        return SolverStatus.FEASIBLE if has_primal else SolverStatus.TIME_LIMIT
    if code == 2:
        return SolverStatus.INFEASIBLE
    if code == 3:
        return SolverStatus.UNBOUNDED
    return SolverStatus.SOLVER_ERROR


class FarmAllocationEngine:
    """Deterministic LP/MILP farm land allocation orchestrator."""

    ENGINE_VERSION = ALLOCATION_ENGINE_VERSION

    def __init__(
        self,
        ranking_engine: Optional[MCDACropRankingEngine] = None,
        catalog_adapter: Optional[CropCatalogAdapter] = None,
        solver_fn: Callable[..., LowLevelSolveResult] = solve_linear_farm_allocation,
    ) -> None:
        self.ranking_engine = ranking_engine or mcda_crop_ranking_engine
        self.catalog_adapter = catalog_adapter or crop_catalog_adapter
        self.solver_fn = solver_fn

    def allocate_land(
        self,
        *,
        farm: FarmProfileSpec,
        crops: Optional[List[str]] = None,
        crop_bounds: Optional[Dict[str, CropAreaBound]] = None,
        include_conditional_crops: bool = False,
        mcda_weights: Optional[MCDAWeightConfig] = None,
        farmer_costs_by_crop: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        farmer_prices_by_crop: Optional[Dict[str, Dict[str, Any]]] = None,
        allow_scale_of_finance_estimates: bool = False,
        allow_validated_forecast: bool = False,
        preferred_market: Optional[str] = None,
        mandi_distance_km: Optional[float] = None,
        marketable_yield_pct: Optional[float] = None,
        additional_selling_cost_inr: float = 0.0,
        min_viable_area_override_ha: Optional[float] = None,
        require_min_viable_area: bool = False,
        duration_days_by_crop: Optional[Dict[str, Optional[float]]] = None,
        active_seasons_by_crop: Optional[Dict[str, Sequence[str]]] = None,
        annualize_by_duration: bool = False,
        run_sensitivity: bool = True,
        ranking_response: Optional[CropRankingResponse] = None,
        db: Optional[Session] = None,
    ) -> FarmAllocationResponse:
        """Evaluates feasibility, finances, and optimizes farm area allocation via HiGHS LP/MILP."""
        warnings: List[str] = []
        missing_inputs: List[str] = []

        # 1. Validate total available farm land in hectares
        land_obs = farm.land.total_available_ha
        if not land_obs.is_available or land_obs.value is None:
            return self._insufficient_response(
                farm_area_ha=0.0,
                message="Available farm land area (hectares) is missing.",
                missing_inputs=["total_available_ha"],
                warnings=["Cannot formulate LP/MILP allocation without verified positive land area."],
            )
        try:
            farm_area_ha = area_to_hectares(land_obs.value, land_obs.unit)
        except UnitConversionError as exc:
            return self._insufficient_response(
                farm_area_ha=0.0,
                message=f"Invalid land area unit '{land_obs.unit}': {exc}",
                missing_inputs=["total_available_ha"],
                warnings=[str(exc)],
            )

        # 2. Validate budget configuration & explicit denominator semantics
        budget_spec: Optional[ResourceLimitSpec] = None
        budget_notes: Optional[str] = None
        if farm.budget is not None and farm.budget.is_configured:
            b_obs = farm.budget.available_budget_inr
            if not b_obs.is_available or b_obs.value is None or not math.isfinite(float(b_obs.value)) or float(b_obs.value) < 0:
                return self._insufficient_response(
                    farm_area_ha=farm_area_ha,
                    message="Financial budget constraint is configured, but verified budget amount (INR) is missing or negative.",
                    missing_inputs=["available_budget_inr"],
                    warnings=["Configured budget constraint cannot be silently ignored; supply a valid non-negative INR budget or unconfigure budget."],
                )
            b_unit = (b_obs.unit or "INR").strip().lower().replace("₹", "inr").replace("rs", "inr")
            b_scope = farm.budget.budget_area_scope
            b_val = float(b_obs.value)
            if b_unit in ("inr", "total", "inr/total"):
                if b_scope in (ObservationAreaScope.PER_TOTAL_FARM_HA, ObservationAreaScope.PER_CULTIVATED_HA):
                    return self._insufficient_response(
                        farm_area_ha=farm_area_ha,
                        message=f"Budget unit '{b_obs.unit}' (total farm INR) conflicts with declared budget_area_scope '{b_scope.value}'.",
                        missing_inputs=["budget_area_scope"],
                        warnings=["Total farm INR budget cannot carry a per-hectare area scope."],
                    )
                b_tot = round(b_val, 2)
                budget_notes = f"Total farm working-capital budget limit ₹{b_tot:,.2f} (INR)."
                budget_spec = ResourceLimitSpec(
                    scope="total_farm",
                    value=b_tot,
                    unit="INR",
                    area_scope_source=ObservationAreaScope.TOTAL_FARM,
                    basis_note=budget_notes,
                )
            elif b_unit in ("inr/ha", "inr/hectare"):
                if b_scope == ObservationAreaScope.PER_TOTAL_FARM_HA:
                    b_tot = round(b_val * farm_area_ha, 2)
                    budget_notes = (
                        f"Per-total-farm-hectare budget ({b_val:,.2f} INR/ha, explicit scope=per_total_farm_ha) "
                        f"converted once using total farm area ({farm_area_ha:.4f} ha) to ₹{b_tot:,.2f} total INR."
                    )
                    budget_spec = ResourceLimitSpec(
                        scope="total_farm",
                        value=b_tot,
                        unit="INR",
                        area_scope_source=ObservationAreaScope.PER_TOTAL_FARM_HA,
                        basis_note=budget_notes,
                    )
                elif b_scope == ObservationAreaScope.PER_CULTIVATED_HA:
                    b_per_cult = round(b_val, 2)
                    budget_notes = (
                        f"Per-cultivated-hectare budget allowance ({b_per_cult:,.2f} INR/ha, explicit scope=per_cultivated_ha): "
                        "enforces sum(x_i * cost_per_ha_i) <= allowance * sum(x_i)."
                    )
                    budget_spec = ResourceLimitSpec(
                        scope="per_cultivated_ha",
                        value=b_per_cult,
                        unit="INR/cultivated_ha",
                        area_scope_source=ObservationAreaScope.PER_CULTIVATED_HA,
                        basis_note=budget_notes,
                    )
                else:
                    return self._insufficient_response(
                        farm_area_ha=farm_area_ha,
                        message=(
                            f"Per-hectare budget unit '{b_obs.unit}' lacks explicit area denominator scope "
                            "(expected PER_TOTAL_FARM_HA or PER_CULTIVATED_HA); refusing to assume farm area."
                        ),
                        missing_inputs=["budget_area_scope"],
                        warnings=["Specify budget_area_scope explicitly when providing an INR/ha budget observation."],
                    )
            else:
                return self._insufficient_response(
                    farm_area_ha=farm_area_ha,
                    message=f"Incompatible farm budget unit '{b_obs.unit}' (expected INR or INR/ha).",
                    missing_inputs=["available_budget_inr_unit"],
                    warnings=[f"Configured budget unit '{b_obs.unit}' cannot be reconciled with cultivation costs."],
                )

        # 3. Validate farm water availability & explicit observation denominator scope
        candidate_water_spec: Optional[ResourceLimitSpec] = None
        water_supply_notes: Optional[str] = None
        water_scope_omission_reason: Optional[str] = None
        water_obs = farm.water.available_water_m3
        if water_obs.is_available and water_obs.value is not None:
            try:
                w_mode, w_norm_val, w_canon_unit = resolve_water_supply_observation(water_obs.value, water_obs.unit)
            except UnitConversionError as exc:
                return self._insufficient_response(
                    farm_area_ha=farm_area_ha,
                    message=f"Incompatible farm water unit '{water_obs.unit}': {exc}",
                    missing_inputs=["available_water_m3_unit"],
                    warnings=[f"Farm water observation unit '{water_obs.unit}' rejected cleanly: {exc}"],
                )
            w_scope = farm.water.water_area_scope
            if w_mode == "total":
                if w_scope in (ObservationAreaScope.PER_TOTAL_FARM_HA, ObservationAreaScope.PER_CULTIVATED_HA):
                    return self._insufficient_response(
                        farm_area_ha=farm_area_ha,
                        message=f"Farm water volume unit '{water_obs.unit}' conflicts with declared water_area_scope '{w_scope.value}'.",
                        missing_inputs=["water_area_scope"],
                        warnings=["Volumetric m3/l/kl water supply cannot carry a per-hectare denominator scope."],
                    )
                w_tot = round(w_norm_val, 4)
                water_supply_notes = f"Verified farm-total irrigation water pool: {w_tot:,.2f} m3 shared across all crops."
                candidate_water_spec = ResourceLimitSpec(
                    scope="total_farm",
                    value=w_tot,
                    unit="m3",
                    area_scope_source=ObservationAreaScope.TOTAL_FARM,
                    basis_note=water_supply_notes,
                )
            else:
                if w_scope == ObservationAreaScope.PER_TOTAL_FARM_HA:
                    w_tot = round(w_norm_val * farm_area_ha, 4)
                    water_supply_notes = (
                        f"Per-total-farm-hectare water ({w_norm_val:,.2f} {w_canon_unit}, explicit scope=per_total_farm_ha) "
                        f"converted once using total farm area ({farm_area_ha:.4f} ha) to {w_tot:,.2f} m3 total."
                    )
                    candidate_water_spec = ResourceLimitSpec(
                        scope="total_farm",
                        value=w_tot,
                        unit="m3",
                        area_scope_source=ObservationAreaScope.PER_TOTAL_FARM_HA,
                        basis_note=water_supply_notes,
                    )
                elif w_scope == ObservationAreaScope.PER_CULTIVATED_HA:
                    w_per_cult = round(w_norm_val, 4)
                    water_supply_notes = (
                        f"Per-cultivated-hectare water allowance ({w_per_cult:,.2f} m3/ha, explicit scope=per_cultivated_ha): "
                        "enforces sum(x_i * net_irrig_i) <= allowance * sum(x_i)."
                    )
                    candidate_water_spec = ResourceLimitSpec(
                        scope="per_cultivated_ha",
                        value=w_per_cult,
                        unit="m3/cultivated_ha",
                        area_scope_source=ObservationAreaScope.PER_CULTIVATED_HA,
                        basis_note=water_supply_notes,
                    )
                else:
                    water_scope_omission_reason = (
                        f"Water observation unit '{water_obs.unit}' lacks verified area denominator scope "
                        "(per_total_farm_ha vs per_cultivated_ha); marking water constraint unavailable rather than assuming an area."
                    )
                    if farm.water.water_budget_enforced:
                        return self._insufficient_response(
                            farm_area_ha=farm_area_ha,
                            message=water_scope_omission_reason,
                            missing_inputs=["water_area_scope"],
                            warnings=[water_scope_omission_reason],
                        )
                    warnings.append(water_scope_omission_reason)
                    missing_inputs.append("water_area_scope")
        elif farm.water.water_budget_enforced:
            return self._insufficient_response(
                farm_area_ha=farm_area_ha,
                message="Volumetric water budget is enforced, but farm available irrigation water volume is missing.",
                missing_inputs=["available_water_m3"],
                warnings=["Water optimization is unavailable without verified farm water volume; enforced constraint cannot be dropped."],
            )

        # 4. Run or reuse Milestone 3 MCDA + Feasibility + Financial evaluation
        eval_farm = farm
        if (land_obs.unit or "").strip().lower() not in ("ha", "hectare", "hectares"):
            eval_farm = farm.model_copy(
                update={
                    "land": farm.land.model_copy(
                        update={
                            "total_available_ha": land_obs.model_copy(
                                update={"value": farm_area_ha, "unit": "ha"}
                            )
                        }
                    )
                }
            )
        ranking = ranking_response or self.ranking_engine.rank_crops(
            farm=eval_farm,
            crops=crops,
            weights=mcda_weights,
            farmer_costs_by_crop=farmer_costs_by_crop,
            farmer_prices_by_crop=farmer_prices_by_crop,
            allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
            allow_validated_forecast=allow_validated_forecast,
            preferred_market=preferred_market,
            mandi_distance_km=mandi_distance_km,
            marketable_yield_pct=marketable_yield_pct,
            additional_selling_cost_inr=additional_selling_cost_inr,
            min_viable_area_override_ha=min_viable_area_override_ha,
            run_sensitivity=False,
            db=db,
        )

        excluded_out: List[ExcludedAllocationCrop] = []
        conditional_sep_out: List[ExcludedAllocationCrop] = []

        for ex in ranking.excluded_crops:
            cat = "INFEASIBLE" if ex.feasibility_status == FeasibilityStatus.INFEASIBLE else "INSUFFICIENT_DATA"
            excluded_out.append(ExcludedAllocationCrop(
                crop_id=ex.crop_id,
                crop_name=ex.crop_name,
                feasibility_status=ex.feasibility_status.value,
                allocated_area_ha=0.0,
                exclusion_category=cat,
                reasons=list(ex.exclusion_reasons),
                missing_inputs=list(ex.missing_inputs),
            ))

        candidate_recs: List[RankedCropRecommendation] = list(ranking.primary_ranked_crops)
        portfolio_meta_by_id: Dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {}
        is_conditional_run = False
        if include_conditional_crops and ranking.conditional_ranked_crops:
            is_conditional_run = True
            candidate_recs.extend(ranking.conditional_ranked_crops)
            warnings.append(
                "Experimental conditional scenario enabled: conditionally feasible crops were included and carry unresolved constraint/data warnings."
            )
            for cre in ranking.conditional_ranked_crops:
                warnings.extend(f"[{cre.crop_name}] {w}" for w in cre.feasibility.reasons)
                prov_c = tuple((cre.feasibility.data_provenance or {}).get("portfolio_dependent_constraints") or ())
                if prov_c:
                    portfolio_meta_by_id[cre.crop_id] = (
                        prov_c,
                        tuple(
                            c.reason
                            for c in cre.feasibility.conditional_requirements
                            if c.constraint_name in prov_c
                        ),
                    )
        else:
            for cre in ranking.conditional_ranked_crops:
                # Narrow portfolio-blending exception: permit candidates whose ONLY blocking
                # conditionals are active PER_CULTIVATED_HA average budget/water caps.
                p_ok, p_names, p_reasons = self._classify_portfolio_blending_eligibility(
                    cre,
                    budget_spec=budget_spec,
                    water_spec=candidate_water_spec,
                )
                if p_ok:
                    candidate_recs.append(cre)
                    portfolio_meta_by_id[cre.crop_id] = (p_names, p_reasons)
                else:
                    conditional_sep_out.append(ExcludedAllocationCrop(
                        crop_id=cre.crop_id,
                        crop_name=cre.crop_name,
                        feasibility_status=cre.feasibility_status.value,
                        allocated_area_ha=0.0,
                        exclusion_category="CONDITIONAL_SEPARATED",
                        reasons=list(cre.feasibility.reasons) + list(cre.qualification_warnings),
                        missing_inputs=list(cre.missing_inputs),
                    ))

        bounds_lookup = {k.strip().lower(): v for k, v in (crop_bounds or {}).items()}
        # Validate no bound exceeds or conflicts before filtering crops
        try:
            for _, bnd in bounds_lookup.items():
                if not isinstance(bnd, CropAreaBound):
                    raise ValueError("crop_bounds entries must be CropAreaBound instances.")
        except Exception as exc:
            return self._insufficient_response(
                farm_area_ha=farm_area_ha,
                message=f"Invalid crop_bounds input: {exc}",
                missing_inputs=["crop_bounds"],
                warnings=[str(exc)],
            )

        # 5. Extract validated numeric coefficients per candidate
        rec_by_id: Dict[str, RankedCropRecommendation] = {}
        opt_specs: List[CandidateOptSpec] = []
        water_missing_crops: List[str] = []
        had_non_positive_margin_exclusion = False
        dur_lookup = {
            k.strip().lower(): v for k, v in (duration_days_by_crop or {}).items()
        }
        season_lookup = {
            k.strip().lower(): tuple(
                s.strip().upper() for s in v if s and str(s).strip()
            )
            for k, v in (active_seasons_by_crop or {}).items()
        }
        water_available_flag: Optional[bool] = None
        if candidate_water_spec is not None and candidate_water_spec.value > 0:
            water_available_flag = True
        elif (
            farm.water.available_water_m3.is_available
            and farm.water.available_water_m3.value is not None
        ):
            water_available_flag = float(farm.water.available_water_m3.value) > 0.0

        for rec in sorted(candidate_recs, key=lambda r: r.crop_id):
            fin = rec.financial_summary
            is_unit_mismatch = (
                fin.financial_status == "unsupported_unit"
                or any(
                    cs.criterion_id == "expected_net_return"
                    and cs.evidence_status == CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH
                    for cs in rec.criterion_scores
                )
            )
            if is_unit_mismatch:
                excluded_out.append(ExcludedAllocationCrop(
                    crop_id=rec.crop_id,
                    crop_name=rec.crop_name,
                    feasibility_status=rec.feasibility_status.value,
                    allocated_area_ha=0.0,
                    exclusion_category="INCOMPATIBLE_UNIT",
                    reasons=["Incompatible market price and tonnage yield units; financial return cannot be optimized."],
                    missing_inputs=list(rec.missing_inputs),
                ))
                continue

            if fin.financial_status != "complete" or fin.expected_net_return_per_ha_inr is None or not math.isfinite(float(fin.expected_net_return_per_ha_inr)):
                excluded_out.append(ExcludedAllocationCrop(
                    crop_id=rec.crop_id,
                    crop_name=rec.crop_name,
                    feasibility_status=rec.feasibility_status.value,
                    allocated_area_ha=0.0,
                    exclusion_category="MISSING_FINANCIAL_RETURN",
                    reasons=[
                        "Excluded from optimization: missing validated expected net return per hectare (MCDA score is never substituted)."
                    ],
                    missing_inputs=list(rec.missing_inputs),
                ))
                continue

            if fin.total_costs_inr is None or fin.cost_per_ha_inr is None or not math.isfinite(float(fin.total_costs_inr)) or float(fin.total_costs_inr) < 0:
                excluded_out.append(ExcludedAllocationCrop(
                    crop_id=rec.crop_id,
                    crop_name=rec.crop_name,
                    feasibility_status=rec.feasibility_status.value,
                    allocated_area_ha=0.0,
                    exclusion_category="MISSING_COST",
                    reasons=["Excluded from optimization: verified cultivation/total cost is missing (never treated as zero)."],
                    missing_inputs=list(rec.missing_inputs),
                ))
                continue

            # Consistent linear cash cost per hectare matching expected_net_return_per_ha_inr
            cost_per_ha = round(float(fin.total_costs_inr) / farm_area_ha, 4)

            # Verified crop irrigation requirement (m3/ha)
            wb = rec.feasibility.water_balance
            net_irrig_per_ha: Optional[float] = None
            water_unit_bad = False
            if wb is not None and wb.actual_irrigation_requirement_m3_per_ha.is_available and wb.actual_irrigation_requirement_m3_per_ha.value is not None:
                w_u = (wb.actual_irrigation_requirement_m3_per_ha.unit or "").strip().lower()
                w_v = float(wb.actual_irrigation_requirement_m3_per_ha.value)
                if w_u not in _PER_HA_WATER_UNITS or not math.isfinite(w_v) or w_v < 0:
                    water_unit_bad = True
                else:
                    net_irrig_per_ha = w_v
            if water_unit_bad:
                excluded_out.append(ExcludedAllocationCrop(
                    crop_id=rec.crop_id,
                    crop_name=rec.crop_name,
                    feasibility_status=rec.feasibility_status.value,
                    allocated_area_ha=0.0,
                    exclusion_category="INCOMPATIBLE_UNIT",
                    reasons=["Incompatible net irrigation unit in water balance (expected m3/ha)."],
                    missing_inputs=["actual_irrigation_requirement_m3_per_ha"],
                ))
                continue

            if net_irrig_per_ha is None:
                water_missing_crops.append(rec.crop_id)

            # Resolve verified/explicit min & max bounds
            caller_b = bounds_lookup.get(rec.crop_id.lower()) or bounds_lookup.get(rec.crop_name.lower())
            catalog_crop = self.catalog_adapter.to_canonical_crop(
                rec.crop_name,
                state=farm.state,
                district=farm.district,
            )
            verified_agro_min: Optional[float] = None
            min_basis_parts: List[str] = []

            if min_viable_area_override_ha is not None and min_viable_area_override_ha > 0:
                verified_agro_min = float(min_viable_area_override_ha)
                min_basis_parts.append("caller min_viable_area_override_ha")
            elif (
                catalog_crop is not None
                and catalog_crop.agronomic_requirements.min_viable_area_ha.is_available
                and catalog_crop.agronomic_requirements.min_viable_area_ha.value
            ):
                min_v_obs = catalog_crop.agronomic_requirements.min_viable_area_ha
                verified_agro_min = float(min_v_obs.value)
                min_basis_parts.append(f"verified catalog minimum ({min_v_obs.source})")

            farmer_min = farm.land.farmer_min_viable_area_ha
            bound_min = caller_b.min_area_ha if caller_b is not None else None
            if caller_b is not None and caller_b.min_area_ha is not None and caller_b.min_area_ha > 0:
                min_basis_parts.append(caller_b.source)
            elif farmer_min is not None and farmer_min > 0:
                min_basis_parts.append("FarmProfileSpec.land.farmer_min_viable_area_ha")

            min_candidates = [v for v in (verified_agro_min, farmer_min, bound_min) if v is not None and v > 0]
            applied_min = max(min_candidates) if min_candidates else 0.0
            must_plant = bool(caller_b.must_plant) if caller_b is not None else False

            max_candidates = [farm_area_ha]
            if rec.feasibility.feasible_max_area_ha is not None:
                max_candidates.append(float(rec.feasibility.feasible_max_area_ha))
            if caller_b is not None and caller_b.max_area_ha is not None:
                max_candidates.append(float(caller_b.max_area_ha))
            applied_max = max(0.0, min(max_candidates))

            if applied_min > applied_max + AREA_SOLVER_TOLERANCE:
                return self._infeasible_bounds_response(
                    farm_area_ha=farm_area_ha,
                    budget_spec=budget_spec,
                    water_spec=candidate_water_spec,
                    crop_name=rec.crop_name,
                    applied_min=applied_min,
                    applied_max=applied_max,
                    excluded_crops=excluded_out,
                    conditional_crops_separated=conditional_sep_out,
                    is_conditional_scenario=is_conditional_run,
                    warnings=warnings,
                )

            cons_per_ha_raw = (
                round(float(fin.conservative_return_inr) / farm_area_ha, 4)
                if fin.conservative_return_inr is not None
                else None
            )
            opt_per_ha_raw = (
                round(float(fin.optimistic_return_inr) / farm_area_ha, 4)
                if fin.optimistic_return_inr is not None
                else None
            )

            cid_l = rec.crop_id.lower()
            cname_l = rec.crop_name.lower()
            has_dur_override = cid_l in dur_lookup or cname_l in dur_lookup
            dur_override = (
                dur_lookup[cid_l] if cid_l in dur_lookup else dur_lookup.get(cname_l)
            )
            catalog_matches = catalog_crop is not None and (
                catalog_crop.crop_id == rec.crop_id
                or ranking_response is None
                or annualize_by_duration
            )

            per_cycle_ret = round(float(fin.expected_net_return_per_ha_inr), 4)
            is_perennial_crop = bool(
                catalog_matches and catalog_crop.agronomic_requirements.is_perennial
            )
            dur_days_val: Optional[float] = None
            intensity_basis: Optional[str] = None
            if has_dur_override or catalog_matches or annualize_by_duration:
                cycles = cycles_per_year(
                    catalog_crop if catalog_matches else None,
                    farm.season,
                    water_available_flag,
                    duration_override_days=dur_override,
                )
                if cycles is None:
                    excluded_out.append(ExcludedAllocationCrop(
                        crop_id=rec.crop_id,
                        crop_name=rec.crop_name,
                        feasibility_status=rec.feasibility_status.value,
                        allocated_area_ha=0.0,
                        exclusion_category="MISSING_DURATION",
                        reasons=[
                            "Excluded from annualized allocation: crop duration_days is missing or unspecified; "
                            "refusing implicit x1 assumption."
                        ],
                        missing_inputs=list(dict.fromkeys(list(rec.missing_inputs) + ["duration_days"])),
                    ))
                    continue
                if dur_override is not None and math.isfinite(float(dur_override)) and float(dur_override) > 0:
                    dur_days_val = float(dur_override)
                elif (
                    catalog_matches
                    and catalog_crop.agronomic_requirements.duration_days.is_available
                    and catalog_crop.agronomic_requirements.duration_days.value is not None
                ):
                    dur_days_val = float(
                        duration_to_days(
                            catalog_crop.agronomic_requirements.duration_days.value,
                            catalog_crop.agronomic_requirements.duration_days.unit,
                        )
                    )
                if is_perennial_crop:
                    intensity_basis = "annual_equivalent_perennial=1.0"
                else:
                    intensity_basis = f"cycles_per_year={cycles:g} (duration_days={dur_days_val:g})" if dur_days_val else f"cycles_per_year={cycles:g}"
            else:
                cycles = 1.0
                intensity_basis = "synthetic_single_cycle_passthrough"

            # Explicit occupancy windows bound how many harvests can be counted.
            windows = season_lookup.get(cid_l, season_lookup.get(cname_l))
            if windows and cycles > len(set(windows)):
                cycles = float(len(set(windows)))
                intensity_basis = f"scheduled_cycles={cycles:g}"
            annual_ret_per_ha = round(per_cycle_ret * cycles, 4)
            cons_per_ha = round(cons_per_ha_raw * cycles, 4) if cons_per_ha_raw is not None else None
            opt_per_ha = round(opt_per_ha_raw * cycles, 4) if opt_per_ha_raw is not None else None

            # Task 3: hard-exclude any crop whose expected net margin is <= 0 INR/ha/year
            if annual_ret_per_ha <= 0.0:
                had_non_positive_margin_exclusion = True
                excluded_out.append(ExcludedAllocationCrop(
                    crop_id=rec.crop_id,
                    crop_name=rec.crop_name,
                    feasibility_status=rec.feasibility_status.value,
                    allocated_area_ha=0.0,
                    exclusion_category="NON_POSITIVE_MARGIN",
                    reasons=[
                        "Expected net margin is not positive at observed prices and costs "
                        f"(₹{annual_ret_per_ha:,.2f}/ha/year)."
                    ],
                    missing_inputs=list(rec.missing_inputs),
                ))
                continue

            if (
                catalog_crop is not None
                and catalog_crop.agronomic_requirements.recommended_min_area_ha.is_available
                and catalog_crop.agronomic_requirements.recommended_min_area_ha.value is not None
            ):
                recommended_min_display_ha: Optional[float] = float(
                    catalog_crop.agronomic_requirements.recommended_min_area_ha.value
                )
            else:
                recommended_min_display_ha = None

            if require_min_viable_area and not min_candidates:
                excluded_out.append(ExcludedAllocationCrop(
                    crop_id=rec.crop_id,
                    crop_name=rec.crop_name,
                    feasibility_status=rec.feasibility_status.value,
                    allocated_area_ha=0.0,
                    exclusion_category="MISSING_MIN_VIABLE_AREA",
                    reasons=[
                        "Excluded from optimization: minimum viable area (ha) is unknown; "
                        "supply farmer_min_viable_area_ha or crop_bounds explicitly instead of defaulting."
                    ],
                    missing_inputs=list(dict.fromkeys(list(rec.missing_inputs) + ["min_viable_area_ha"])),
                ))
                continue

            if cid_l in season_lookup or cname_l in season_lookup:
                active_seasons = season_lookup[cid_l] if cid_l in season_lookup else season_lookup[cname_l]
            elif (
                catalog_matches
                and (
                    farm.season is None
                    or farm.season.strip().upper() in ("", "ALL", "ALL_SEASON", "ANNUAL")
                )
                and catalog_crop.agronomic_requirements.season_specs
            ):
                raw_seasons = {
                    cs.season_name.strip().upper()
                    for cs in catalog_crop.agronomic_requirements.season_specs
                    if cs.season_name and cs.season_name.strip()
                }
                if "ALL_SEASON" in raw_seasons or "ANNUAL" in raw_seasons:
                    active_seasons = ("VIRIPPU", "MUNDAKAN", "PUNCHA")
                else:
                    active_seasons = tuple(sorted(raw_seasons))
            else:
                active_seasons = ()

            p_deps, p_reasons = portfolio_meta_by_id.get(rec.crop_id, ((), ()))
            rec_by_id[rec.crop_id] = rec
            opt_specs.append(CandidateOptSpec(
                crop_id=rec.crop_id,
                crop_name=rec.crop_name,
                expected_return_per_ha_inr=annual_ret_per_ha,
                cost_per_ha_inr=round(cost_per_ha * cycles, 4),
                net_irrigation_m3_per_ha=round(net_irrig_per_ha * cycles, 4) if net_irrig_per_ha is not None else None,
                min_area_ha=applied_min,
                max_area_ha=applied_max,
                must_plant=must_plant,
                min_area_basis=", ".join(min_basis_parts) if min_basis_parts else None,
                conservative_return_per_ha_inr=cons_per_ha,
                optimistic_return_per_ha_inr=opt_per_ha,
                portfolio_dependent=bool(p_deps),
                portfolio_dependency_constraints=p_deps,
                portfolio_dependency_reasons=p_reasons,
                cropping_intensity=cycles,
                cropping_intensity_basis=intensity_basis,
                per_cycle_return_per_ha_inr=per_cycle_ret,
                duration_days=dur_days_val,
                is_perennial=is_perennial_crop,
                active_seasons=active_seasons,
                recommended_min_area_display_ha=recommended_min_display_ha,
            ))

        # 6. Resolve whether irrigation water constraint is legally enforceable
        enforced_water_spec: Optional[ResourceLimitSpec] = None
        water_omission_reason: Optional[str] = water_scope_omission_reason
        if candidate_water_spec is not None:
            if water_missing_crops:
                if farm.water.water_budget_enforced:
                    # Drop crops missing verified net irrigation when hard volumetric water budget is enforced
                    filtered_specs: List[CandidateOptSpec] = []
                    for sp in opt_specs:
                        if sp.net_irrigation_m3_per_ha is None:
                            rec = rec_by_id[sp.crop_id]
                            excluded_out.append(ExcludedAllocationCrop(
                                crop_id=sp.crop_id,
                                crop_name=sp.crop_name,
                                feasibility_status=rec.feasibility_status.value,
                                allocated_area_ha=0.0,
                                exclusion_category="MISSING_VERIFIED_WATER",
                                reasons=[
                                    "Enforced volumetric water budget requires verified net irrigation requirement (m3/ha); "
                                    "effective rainfall/soil moisture balance was missing (never fabricated as zero or gross demand)."
                                ],
                                missing_inputs=list(rec.missing_inputs) + ["actual_irrigation_requirement_m3_per_ha"],
                            ))
                        else:
                            filtered_specs.append(sp)
                    opt_specs = filtered_specs
                    if not opt_specs:
                        return self._insufficient_response(
                            farm_area_ha=farm_area_ha,
                            message="Volumetric water budget is enforced, but verified net irrigation requirements (after effective rainfall) are missing for all candidates.",
                            missing_inputs=["actual_irrigation_requirement_m3_per_ha", "effective_rainfall_m3_per_ha"],
                            warnings=["Water optimization unavailable: missing effective rainfall or crop irrigation demand; allocation halted cleanly."],
                            excluded_crops=excluded_out,
                            conditional_crops_separated=conditional_sep_out,
                            is_conditional_scenario=is_conditional_run,
                        )
                    enforced_water_spec = candidate_water_spec
                else:
                    # Non-enforced optional water supply + incomplete net irrigation (e.g. conditional effective rainfall unknown)
                    water_omission_reason = (
                        "Effective rainfall/soil moisture or net crop irrigation requirement is unavailable for one or more candidates; "
                        "water constraint omitted rather than assuming zero irrigation or unadjusted gross demand (allocation is NOT water-constrained)."
                    )
                    warnings.append(water_omission_reason)
                    missing_inputs.append("actual_irrigation_requirement_m3_per_ha")
            else:
                enforced_water_spec = candidate_water_spec
        elif water_omission_reason is None:
            water_omission_reason = (
                "Farm available irrigation water volume not configured; water constraint omitted (not treated as zero or unlimited verified water)."
            )

        # Ensure water-portfolio-dependent candidates never enter LP when the per_cultivated_ha water constraint was omitted
        if not include_conditional_crops and (
            enforced_water_spec is None or enforced_water_spec.scope != "per_cultivated_ha"
        ):
            filtered_for_water_cap: List[CandidateOptSpec] = []
            for sp in opt_specs:
                if "actual_irrigation_water_balance" in sp.portfolio_dependency_constraints:
                    rec = rec_by_id[sp.crop_id]
                    conditional_sep_out.append(ExcludedAllocationCrop(
                        crop_id=sp.crop_id,
                        crop_name=sp.crop_name,
                        feasibility_status=rec.feasibility_status.value,
                        allocated_area_ha=0.0,
                        exclusion_category="CONDITIONAL_SEPARATED",
                        reasons=list(sp.portfolio_dependency_reasons)
                        + ["Excluded from portfolio blending because the per_cultivated_ha water constraint is not active/enforced."],
                        missing_inputs=list(rec.missing_inputs),
                    ))
                else:
                    filtered_for_water_cap.append(sp)
            opt_specs = filtered_for_water_cap

        if not opt_specs:
            if had_non_positive_margin_exclusion and not any(
                ex.exclusion_category in ("INFEASIBLE", "INSUFFICIENT_DATA")
                for ex in excluded_out
            ):
                warnings.append(
                    "All financially complete candidates had non-positive expected net margin and were excluded; 0.00 ha allocated."
                )
                zero_validation = validate_allocation_solution(
                    crop_allocations=[],
                    excluded_crops=excluded_out,
                    conditional_crops_separated=conditional_sep_out,
                    farm_area_ha=farm_area_ha,
                    available_budget_inr=budget_spec,
                    available_water_m3=enforced_water_spec,
                    solver_reported_objective_inr=0.0,
                    allow_conditional=is_conditional_run,
                )
                return FarmAllocationResponse(
                    allocation_engine_version=self.ENGINE_VERSION,
                    solver_method=SolverMethod.NOT_INVOKED,
                    solver_status=SolverStatus.OPTIMAL,
                    solver_message="Optimal 0.00 ha fallow decision: all candidate crops had non-positive expected net margin.",
                    solver_runtime_ms=0.0,
                    uses_binary_variables=False,
                    is_conditional_scenario=is_conditional_run,
                    objective_value_inr=0.0,
                    farm_area_ha=round(farm_area_ha, 6),
                    allocated_area_ha=0.0,
                    unused_area_ha=round(farm_area_ha, 6),
                    total_cultivation_cost_inr=0.0,
                    total_irrigation_water_m3=0.0 if enforced_water_spec is not None else None,
                    water_optimization_available=(enforced_water_spec is not None),
                    budget_optimization_enforced=(budget_spec is not None),
                    crop_allocations=[],
                    excluded_crops=excluded_out,
                    conditional_crops_separated=conditional_sep_out,
                    enforced_constraints=[],
                    omitted_constraints=[],
                    independent_validation=zero_validation,
                    scenario_return_summary=None,
                    sensitivity_analysis=None,
                    missing_inputs=list(dict.fromkeys(missing_inputs)),
                    warnings=list(dict.fromkeys(warnings)),
                    allocation_summary="Optimal 0.00 ha allocated: all candidate crops excluded for non-positive expected net margin.",
                    data_provenance={"ranking_engine_version": ranking.ranking_engine_version},
                )
            return self._insufficient_response(
                farm_area_ha=farm_area_ha,
                message="No feasible crops have complete validated financial returns and costs for optimization.",
                missing_inputs=list(dict.fromkeys(missing_inputs + ["complete_crop_financial_estimates"])),
                warnings=warnings or ["All candidates were excluded by feasibility gating or missing financial/cost data."],
                excluded_crops=excluded_out,
                conditional_crops_separated=conditional_sep_out,
                is_conditional_scenario=is_conditional_run,
            )

        # 7. Solve mathematical LP / MILP
        solve_res = self.solver_fn(
            candidates=opt_specs,
            farm_area_ha=farm_area_ha,
            budget_limit_inr=budget_spec,
            water_limit_m3=enforced_water_spec,
        )

        enforced_summaries: List[AllocationConstraintSummary] = []
        omitted_summaries: List[AllocationConstraintSummary] = []
        crop_items: List[CropAllocationItem] = []

        if solve_res.status not in (SolverStatus.OPTIMAL, SolverStatus.FEASIBLE) or solve_res.x_by_crop is None:
            if budget_spec is not None:
                enforced_summaries.append(AllocationConstraintSummary(
                    constraint_name="financial_budget",
                    enforced=True,
                    unit=budget_spec.unit,
                    area_scope=budget_spec.area_scope_source.value,
                    limit_value=budget_spec.value,
                    notes=budget_notes,
                ))
            else:
                omitted_summaries.append(AllocationConstraintSummary(
                    constraint_name="financial_budget",
                    enforced=False,
                    unit="INR",
                    omission_reason="Farmer capital budget not configured; constraint omitted.",
                ))
            if enforced_water_spec is not None:
                enforced_summaries.append(AllocationConstraintSummary(
                    constraint_name="irrigation_water",
                    enforced=True,
                    unit=enforced_water_spec.unit,
                    area_scope=enforced_water_spec.area_scope_source.value,
                    limit_value=enforced_water_spec.value,
                    notes=water_supply_notes,
                ))
            else:
                omitted_summaries.append(AllocationConstraintSummary(
                    constraint_name="irrigation_water",
                    enforced=False,
                    unit="m3",
                    omission_reason=water_omission_reason,
                ))

            fail_warnings = list(warnings)
            fail_warnings.append(f"Solver terminated with {solve_res.status.value}: {solve_res.message}")
            return FarmAllocationResponse(
                allocation_engine_version=self.ENGINE_VERSION,
                solver_method=solve_res.method,
                solver_status=solve_res.status,
                solver_message=solve_res.message,
                solver_runtime_ms=solve_res.runtime_ms,
                uses_binary_variables=solve_res.uses_binary,
                is_conditional_scenario=is_conditional_run,
                objective_value_inr=None,
                farm_area_ha=round(farm_area_ha, 6),
                allocated_area_ha=0.0,
                unused_area_ha=round(farm_area_ha, 6),
                total_cultivation_cost_inr=0.0,
                total_irrigation_water_m3=0.0 if enforced_water_spec is not None else None,
                water_optimization_available=(enforced_water_spec is not None),
                budget_optimization_enforced=(budget_spec is not None),
                crop_allocations=[],
                excluded_crops=excluded_out,
                conditional_crops_separated=conditional_sep_out,
                enforced_constraints=enforced_summaries,
                omitted_constraints=omitted_summaries,
                independent_validation=None,
                scenario_return_summary=None,
                sensitivity_analysis=None,
                missing_inputs=list(dict.fromkeys(missing_inputs)),
                warnings=list(dict.fromkeys(fail_warnings)),
                allocation_summary=f"Optimization could not produce a valid allocation ({solve_res.status.value}): {solve_res.message}",
                data_provenance={"ranking_engine_version": ranking.ranking_engine_version},
            )

        # 8. Build rich unit-explicit crop allocation breakdown
        total_alloc = 0.0
        total_cost = 0.0
        total_water: Optional[float] = 0.0 if all(sp.net_irrigation_m3_per_ha is not None for sp in opt_specs) else None
        cons_total_acc = 0.0
        exp_total_acc = 0.0
        opt_total_acc = 0.0
        n_with_scen = 0
        n_without_scen = 0

        for sp in opt_specs:
            rec = rec_by_id[sp.crop_id]
            fin = rec.financial_summary
            x_i = float(solve_res.x_by_crop.get(sp.crop_id, 0.0))
            y_i = solve_res.y_by_crop.get(sp.crop_id) if solve_res.y_by_crop else None
            pct_farm = round((x_i / farm_area_ha) * 100.0, 2) if farm_area_ha > 0 else 0.0
            crop_ret_tot = round(x_i * sp.expected_return_per_ha_inr, 2)
            crop_cost_tot = round(x_i * sp.cost_per_ha_inr, 2)
            crop_water_tot = (
                round(x_i * sp.net_irrigation_m3_per_ha, 2)
                if sp.net_irrigation_m3_per_ha is not None
                else None
            )
            cons_tot = round(x_i * sp.conservative_return_per_ha_inr, 2) if sp.conservative_return_per_ha_inr is not None else None
            opt_tot = round(x_i * sp.optimistic_return_per_ha_inr, 2) if sp.optimistic_return_per_ha_inr is not None else None

            total_alloc += x_i
            total_cost += crop_cost_tot
            if total_water is not None and crop_water_tot is not None:
                total_water += crop_water_tot

            exp_total_acc += crop_ret_tot
            if x_i > AREA_SOLVER_TOLERANCE:
                if cons_tot is not None and opt_tot is not None:
                    cons_total_acc += cons_tot
                    opt_total_acc += opt_tot
                    n_with_scen += 1
                else:
                    n_without_scen += 1

            expl = self._explain_crop_decision(
                spec=sp,
                x_i=x_i,
                y_i=y_i,
                pct_farm=pct_farm,
                budget_limit_inr=budget_spec,
                water_limit_m3=enforced_water_spec,
            )
            if sp.portfolio_dependent and x_i > AREA_SOLVER_TOLERANCE:
                warnings.append(
                    f"[{sp.crop_name}] Allocated {x_i:.4f} ha via multi-crop portfolio blending; "
                    f"crop does not independently satisfy the per_cultivated_ha cap ({'; '.join(sp.portfolio_dependency_reasons)})."
                )
            crop_items.append(CropAllocationItem(
                crop_id=sp.crop_id,
                crop_name=sp.crop_name,
                canonical_market_name=rec.canonical_market_name,
                feasibility_status=rec.feasibility_status.value,
                mcda_rank=rec.priority_rank,
                mcda_score=rec.total_score,
                mcda_evidence_quality=rec.evidence_quality,
                allocated_area_ha=round(x_i, 6),
                allocated_pct_of_farm=pct_farm,
                selected_binary_y=y_i,
                must_plant=sp.must_plant,
                applied_min_area_ha=round(sp.min_area_ha, 6),
                applied_max_area_ha=round(sp.max_area_ha, 6),
                min_area_basis=sp.min_area_basis,
                recommended_min_area_display_ha=sp.recommended_min_area_display_ha,
                recommended_min_area_display_note=(
                    "Advisory recommended minimum area for display only (not enforced as a biological feasibility floor)."
                    if sp.recommended_min_area_display_ha is not None
                    else None
                ),
                cropping_intensity=sp.cropping_intensity,
                cropping_intensity_basis=sp.cropping_intensity_basis,
                duration_days=sp.duration_days,
                is_perennial=sp.is_perennial,
                active_seasons=list(sp.active_seasons),
                expected_net_return_per_cycle_per_ha_inr=sp.per_cycle_return_per_ha_inr,
                expected_net_return_per_ha_inr=sp.expected_return_per_ha_inr,
                expected_total_net_return_inr=crop_ret_tot,
                cultivation_cost_per_ha_inr=sp.cost_per_ha_inr,
                total_cultivation_cost_inr=crop_cost_tot,
                net_irrigation_requirement_m3_per_ha=sp.net_irrigation_m3_per_ha,
                total_irrigation_water_m3=crop_water_tot,
                conservative_total_net_return_inr=cons_tot,
                optimistic_total_net_return_inr=opt_tot,
                forecast_status=fin.forecast_status,
                forecast_model_version=fin.forecast_model_version,
                portfolio_dependent=sp.portfolio_dependent,
                portfolio_dependency_reasons=list(sp.portfolio_dependency_reasons),
                allocation_explanation=expl,
                data_provenance=rec.data_provenance,
            ))

        # Sort allocated crops first (largest area -> crop_id) for readability
        crop_items.sort(key=lambda item: (-item.allocated_area_ha, item.crop_id))

        season_land_usage_ha: Dict[str, float] = {}
        for item in crop_items:
            for s_key in item.active_seasons:
                s_norm = s_key.strip().upper()
                if s_norm:
                    season_land_usage_ha[s_norm] = round(
                        season_land_usage_ha.get(s_norm, 0.0) + float(item.allocated_area_ha), 6
                    )
        season_indexed_plan = seasonal_rotation(crop_items)
        physical_footprint_ha = (
            max(season_land_usage_ha.values(), default=0.0)
            if season_indexed_plan and season_land_usage_ha
            else total_alloc
        )
        unused_ha = round(max(0.0, farm_area_ha - physical_footprint_ha), 6)
        if unused_ha > AREA_SOLVER_TOLERANCE:
            warnings.append(
                f"{unused_ha:.4f} ha left unplanted because planting more would reduce expected net return or violate constraints."
            )

        enforced_summaries.append(AllocationConstraintSummary(
            constraint_name="total_available_land",
            enforced=True,
            unit="ha",
            area_scope="total_farm",
            limit_value=round(farm_area_ha, 6),
            used_value=round(physical_footprint_ha, 6),
            slack_value=unused_ha,
            utilization_pct=round((physical_footprint_ha / farm_area_ha) * 100.0, 2) if farm_area_ha > 0 else 0.0,
            notes="Verified available farm area limit (season-indexed sequential occupancy supported)."
            if season_indexed_plan
            else "Verified available farm area limit (allows partial/unused land).",
        ))

        if budget_spec is not None:
            if budget_spec.scope == "per_cultivated_ha":
                used_b = round(total_cost / total_alloc, 2) if total_alloc > AREA_SOLVER_TOLERANCE else 0.0
                b_slack = round(max(0.0, budget_spec.value - used_b), 2)
                b_util = round((used_b / budget_spec.value) * 100.0, 2) if budget_spec.value > 0 else 0.0
            else:
                used_b = round(total_cost, 2)
                b_slack = round(max(0.0, budget_spec.value - total_cost), 2)
                b_util = round((total_cost / budget_spec.value) * 100.0, 2) if budget_spec.value > 0 else 0.0
            enforced_summaries.append(AllocationConstraintSummary(
                constraint_name="financial_budget",
                enforced=True,
                unit=budget_spec.unit,
                area_scope=budget_spec.area_scope_source.value,
                limit_value=budget_spec.value,
                used_value=used_b,
                slack_value=b_slack,
                utilization_pct=b_util,
                notes=budget_notes,
            ))
        else:
            omitted_summaries.append(AllocationConstraintSummary(
                constraint_name="financial_budget",
                enforced=False,
                unit="INR",
                used_value=round(total_cost, 2),
                omission_reason="Farmer capital budget not configured; omitted (not treated as zero or unlimited verified funds).",
            ))

        if enforced_water_spec is not None and total_water is not None:
            if enforced_water_spec.scope == "per_cultivated_ha":
                used_w = round(total_water / total_alloc, 2) if total_alloc > AREA_SOLVER_TOLERANCE else 0.0
                w_slack = round(max(0.0, enforced_water_spec.value - used_w), 2)
                w_util = round((used_w / enforced_water_spec.value) * 100.0, 2) if enforced_water_spec.value > 0 else 0.0
            else:
                used_w = round(total_water, 2)
                w_slack = round(max(0.0, enforced_water_spec.value - total_water), 2)
                w_util = round((total_water / enforced_water_spec.value) * 100.0, 2) if enforced_water_spec.value > 0 else 0.0
            enforced_summaries.append(AllocationConstraintSummary(
                constraint_name="irrigation_water",
                enforced=True,
                unit=enforced_water_spec.unit,
                area_scope=enforced_water_spec.area_scope_source.value,
                limit_value=enforced_water_spec.value,
                used_value=used_w,
                slack_value=w_slack,
                utilization_pct=w_util,
                notes=water_supply_notes,
            ))
        else:
            omitted_summaries.append(AllocationConstraintSummary(
                constraint_name="irrigation_water",
                enforced=False,
                unit="m3",
                used_value=round(total_water, 2) if total_water is not None else None,
                omission_reason=water_omission_reason,
            ))

        # 9. Independent validation (never trust solver status blindly!)
        validation = validate_allocation_solution(
            crop_allocations=crop_items,
            excluded_crops=excluded_out,
            conditional_crops_separated=conditional_sep_out,
            farm_area_ha=farm_area_ha,
            available_budget_inr=budget_spec,
            available_water_m3=enforced_water_spec,
            solver_reported_objective_inr=solve_res.objective_inr,
            allow_conditional=is_conditional_run,
        )
        final_status = solve_res.status
        if not validation.is_valid:
            if solve_res.status == SolverStatus.FEASIBLE:
                # Time-limited incumbent failed independent validation -> reject without returning broken allocation!
                fail_warnings = list(warnings)
                fail_warnings.append("Time-limited primal incumbent failed independent constraint validation and was discarded.")
                fail_warnings.extend(f"Independent validation failed: {v}" for v in validation.violations)
                return FarmAllocationResponse(
                    allocation_engine_version=self.ENGINE_VERSION,
                    solver_method=solve_res.method,
                    solver_status=SolverStatus.TIME_LIMIT,
                    solver_message=f"Time limit reached without a valid feasible incumbent ({solve_res.message}).",
                    solver_runtime_ms=solve_res.runtime_ms,
                    uses_binary_variables=solve_res.uses_binary,
                    is_conditional_scenario=is_conditional_run,
                    objective_value_inr=None,
                    farm_area_ha=round(farm_area_ha, 6),
                    allocated_area_ha=0.0,
                    unused_area_ha=round(farm_area_ha, 6),
                    total_cultivation_cost_inr=0.0,
                    total_irrigation_water_m3=0.0 if enforced_water_spec is not None else None,
                    water_optimization_available=(enforced_water_spec is not None),
                    budget_optimization_enforced=(budget_spec is not None),
                    crop_allocations=[],
                    excluded_crops=excluded_out,
                    conditional_crops_separated=conditional_sep_out,
                    enforced_constraints=enforced_summaries,
                    omitted_constraints=omitted_summaries,
                    independent_validation=validation,
                    scenario_return_summary=None,
                    sensitivity_analysis=None,
                    missing_inputs=list(dict.fromkeys(missing_inputs)),
                    warnings=list(dict.fromkeys(fail_warnings)),
                    allocation_summary="Time limit reached before a constraint-valid allocation incumbent was found; no allocation returned.",
                    data_provenance={"ranking_engine_version": ranking.ranking_engine_version},
                )
            final_status = SolverStatus.SOLVER_ERROR
            warnings.extend(f"Independent validation failed: {v}" for v in validation.violations)
        elif solve_res.status == SolverStatus.FEASIBLE:
            warnings.append(
                "Solver reached iteration/time limit and stopped at an independently validated FEASIBLE incumbent (not proven OPTIMAL)."
            )

        # 10. Scenario summary over allocated crops (without invented probabilities)
        scen_avail = (n_with_scen > 0 and n_without_scen == 0)
        scen_summary = AllocationScenarioSummary(
            available=scen_avail,
            crops_with_scenarios=n_with_scen,
            crops_without_scenarios=n_without_scen,
            conservative_total_net_return_inr=round(cons_total_acc, 2) if scen_avail else None,
            expected_total_net_return_inr=round(exp_total_acc, 2),
            optimistic_total_net_return_inr=round(opt_total_acc, 2) if scen_avail else None,
        )

        # 11. Sensitivity analysis across deterministic scenarios
        sensitivity: Optional[Any] = None
        if run_sensitivity:
            baseline_map = {item.crop_id: item.allocated_area_ha for item in crop_items}
            sensitivity = run_allocation_sensitivity(
                candidates=opt_specs,
                farm_area_ha=farm_area_ha,
                budget_limit_inr=budget_spec,
                water_limit_m3=enforced_water_spec,
                baseline_status=final_status,
                baseline_allocations_ha=baseline_map,
                baseline_objective_inr=solve_res.objective_inr,
                solve_fn=self.solver_fn,
            )

        uses_portfolio_blending = any(
            item.portfolio_dependent and item.allocated_area_ha > AREA_SOLVER_TOLERANCE
            for item in crop_items
        )
        if total_alloc <= AREA_SOLVER_TOLERANCE and any(item.portfolio_dependent for item in crop_items):
            warnings.append(
                "No crop received a positive allocation (0.00 ha planted): portfolio-dependent candidate(s) "
                "exceeded the per_cultivated_ha cap without compensating lower-intensity companion crops."
            )

        active_parts = [
            f"{item.crop_name}: {item.allocated_area_ha:.2f} ha ({item.allocated_pct_of_farm:.1f}%)"
            for item in crop_items
            if item.allocated_area_ha > AREA_SOLVER_TOLERANCE
        ]
        summary_str = (
            f"Solver {final_status.value} ({solve_res.method.value}): allocated {total_alloc:.2f}/{farm_area_ha:.2f} ha "
            f"[{', '.join(active_parts) if active_parts else '0.00 ha planted'}]; "
            f"modeled expected net return ₹{round(exp_total_acc, 2):,.2f}."
        )
        if uses_portfolio_blending:
            summary_str = f"[PORTFOLIO-BLENDED PER_CULTIVATED_HA] {summary_str}"
        if is_conditional_run:
            summary_str = f"[CONDITIONAL SCENARIO] {summary_str}"

        return FarmAllocationResponse(
            allocation_engine_version=self.ENGINE_VERSION,
            solver_method=solve_res.method,
            solver_status=final_status,
            solver_message=solve_res.message,
            solver_runtime_ms=solve_res.runtime_ms,
            uses_binary_variables=solve_res.uses_binary,
            is_conditional_scenario=is_conditional_run,
            uses_portfolio_blending=uses_portfolio_blending,
            objective_basis=(
                "INR_per_ha_per_year"
                if any(
                    item.cropping_intensity_basis != "synthetic_single_cycle_passthrough"
                    for item in crop_items
                )
                else "INR_per_ha_per_cycle"
            ),
            objective_value_inr=round(float(solve_res.objective_inr), 2) if solve_res.objective_inr is not None else None,
            season_land_usage_ha=season_land_usage_ha,
            farm_area_ha=round(farm_area_ha, 6),
            allocated_area_ha=round(physical_footprint_ha, 6),
            unused_area_ha=unused_ha,
            total_cultivation_cost_inr=round(total_cost, 2),
            total_irrigation_water_m3=round(total_water, 2) if total_water is not None else None,
            water_optimization_available=(enforced_water_spec is not None),
            budget_optimization_enforced=(budget_spec is not None),
            crop_allocations=crop_items,
            excluded_crops=excluded_out,
            conditional_crops_separated=conditional_sep_out,
            enforced_constraints=enforced_summaries,
            omitted_constraints=omitted_summaries,
            independent_validation=validation,
            scenario_return_summary=scen_summary,
            sensitivity_analysis=sensitivity,
            missing_inputs=list(dict.fromkeys(missing_inputs)),
            warnings=list(dict.fromkeys(warnings)),
            allocation_summary=summary_str,
            data_provenance={
                "ranking_engine_version": ranking.ranking_engine_version,
                "farm_context": ranking.farm_context,
                "cost_definition": "total_costs_inr / farm_area_ha (cultivation investment + post-harvest freight/selling fees)",
            },
        )

    @staticmethod
    def _classify_portfolio_blending_eligibility(
        rec: RankedCropRecommendation,
        *,
        budget_spec: Optional[ResourceLimitSpec],
        water_spec: Optional[ResourceLimitSpec],
    ) -> tuple[bool, tuple[str, ...], tuple[str, ...]]:
        """Grants optimization eligibility when every conditional blocker is an active PER_CULTIVATED_HA portfolio cap."""
        feas = rec.feasibility
        if rec.feasibility_status != FeasibilityStatus.CONDITIONALLY_FEASIBLE:
            return (False, (), ())
        if feas.hard_failures or feas.unknown_constraints:
            return (False, (), ())

        fin = rec.financial_summary
        if (
            fin.financial_status != "complete"
            or fin.expected_net_return_per_ha_inr is None
            or not math.isfinite(float(fin.expected_net_return_per_ha_inr))
            or fin.total_costs_inr is None
            or fin.cost_per_ha_inr is None
            or not math.isfinite(float(fin.total_costs_inr))
            or float(fin.total_costs_inr) < 0
        ):
            return (False, (), ())

        prov_tags = list((feas.data_provenance or {}).get("portfolio_dependent_constraints") or [])
        allowed_portfolio_names = {"budget_inr", "actual_irrigation_water_balance"}
        if not prov_tags or any(name not in allowed_portfolio_names for name in prov_tags):
            return (False, (), ())
        if not feas.conditional_requirements:
            return (False, (), ())

        cond_names = {c.constraint_name for c in feas.conditional_requirements}
        if not cond_names.issubset(set(prov_tags)):
            return (False, (), ())

        if "budget_inr" in cond_names and (
            budget_spec is None or budget_spec.scope != "per_cultivated_ha"
        ):
            return (False, (), ())
        if "actual_irrigation_water_balance" in cond_names and (
            water_spec is None or water_spec.scope != "per_cultivated_ha"
        ):
            return (False, (), ())

        reasons = tuple(c.reason for c in feas.conditional_requirements)
        return (True, tuple(sorted(cond_names)), reasons)

    @staticmethod
    def _explain_crop_decision(
        *,
        spec: CandidateOptSpec,
        x_i: float,
        y_i: Optional[int],
        pct_farm: float,
        budget_limit_inr: Optional[Union[float, ResourceLimitSpec]],
        water_limit_m3: Optional[Union[float, ResourceLimitSpec]],
    ) -> str:
        if x_i <= AREA_SOLVER_TOLERANCE:
            if spec.portfolio_dependent:
                return (
                    "Allocated 0.00 ha (not planted): exceeds the per_cultivated_ha cap individually "
                    "and lacked compensating companion crops or marginal return in the portfolio "
                    f"({'; '.join(spec.portfolio_dependency_reasons)})."
                )
            if spec.expected_return_per_ha_inr <= 0:
                return (
                    f"Allocated 0.00 ha because modeled expected net return is non-positive "
                    f"(₹{spec.expected_return_per_ha_inr:,.2f}/ha)."
                )
            if y_i == 0 and spec.min_area_ha > 0:
                return (
                    f"Unselected (0.00 ha, y=0) because alternative crops achieved higher return per scarce "
                    f"land/resource or verified minimum plot ({spec.min_area_ha:.2f} ha) was uneconomical."
                )
            return (
                f"Allocated 0.00 ha because higher net-return crops filled binding land"
                f"{'/budget' if budget_limit_inr is not None else ''}"
                f"{'/water' if water_limit_m3 is not None else ''} limits (expected ₹{spec.expected_return_per_ha_inr:,.2f}/ha)."
            )
        base = (
            f"Allocated {x_i:.4f} ha ({pct_farm:.1f}% of farm) earning modeled ₹{spec.expected_return_per_ha_inr:,.2f}/ha "
            f"(outlay ₹{spec.cost_per_ha_inr:,.2f}/ha"
            + (f", net irrigation {spec.net_irrigation_m3_per_ha:.1f} m3/ha" if spec.net_irrigation_m3_per_ha is not None else "")
            + ")."
        )
        if spec.portfolio_dependent:
            return (
                f"{base} Eligibility depended on combined multi-crop portfolio blending satisfying the "
                "per_cultivated_ha cap (crop does NOT independently satisfy the cap standalone: "
                f"{'; '.join(spec.portfolio_dependency_reasons)})."
            )
        return base

    def _infeasible_bounds_response(
        self,
        *,
        farm_area_ha: float,
        budget_spec: Optional[ResourceLimitSpec],
        water_spec: Optional[ResourceLimitSpec],
        crop_name: str,
        applied_min: float,
        applied_max: float,
        excluded_crops: List[ExcludedAllocationCrop],
        conditional_crops_separated: List[ExcludedAllocationCrop],
        is_conditional_scenario: bool,
        warnings: List[str],
    ) -> FarmAllocationResponse:
        msg = (
            f"Contradictory crop area bounds for {crop_name}: minimum area ({applied_min:.4f} ha) "
            f"exceeds maximum feasible/farm area ({applied_max:.4f} ha)."
        )
        return FarmAllocationResponse(
            allocation_engine_version=self.ENGINE_VERSION,
            solver_method=SolverMethod.NOT_INVOKED,
            solver_status=SolverStatus.INFEASIBLE,
            solver_message=msg,
            solver_runtime_ms=0.0,
            uses_binary_variables=False,
            is_conditional_scenario=is_conditional_scenario,
            objective_value_inr=None,
            farm_area_ha=round(farm_area_ha, 6),
            allocated_area_ha=0.0,
            unused_area_ha=round(farm_area_ha, 6),
            total_cultivation_cost_inr=0.0,
            total_irrigation_water_m3=None,
            water_optimization_available=(water_spec is not None),
            budget_optimization_enforced=(budget_spec is not None),
            crop_allocations=[],
            excluded_crops=excluded_crops,
            conditional_crops_separated=conditional_crops_separated,
            enforced_constraints=[],
            omitted_constraints=[],
            independent_validation=None,
            scenario_return_summary=None,
            sensitivity_analysis=None,
            missing_inputs=[],
            warnings=list(dict.fromkeys(warnings + [msg])),
            allocation_summary=f"Allocation rejected ({SolverStatus.INFEASIBLE.value}): {msg}",
            data_provenance={},
        )

    def _insufficient_response(
        self,
        *,
        farm_area_ha: float,
        message: str,
        missing_inputs: List[str],
        warnings: List[str],
        excluded_crops: Optional[List[ExcludedAllocationCrop]] = None,
        conditional_crops_separated: Optional[List[ExcludedAllocationCrop]] = None,
        is_conditional_scenario: bool = False,
    ) -> FarmAllocationResponse:
        return FarmAllocationResponse(
            allocation_engine_version=self.ENGINE_VERSION,
            solver_method=SolverMethod.NOT_INVOKED,
            solver_status=SolverStatus.INSUFFICIENT_DATA,
            solver_message=message,
            solver_runtime_ms=0.0,
            uses_binary_variables=False,
            is_conditional_scenario=is_conditional_scenario,
            objective_value_inr=None,
            farm_area_ha=round(farm_area_ha, 6),
            allocated_area_ha=0.0,
            unused_area_ha=round(farm_area_ha, 6),
            total_cultivation_cost_inr=0.0,
            total_irrigation_water_m3=None,
            water_optimization_available=False,
            budget_optimization_enforced=False,
            crop_allocations=[],
            excluded_crops=excluded_crops or [],
            conditional_crops_separated=conditional_crops_separated or [],
            enforced_constraints=[],
            omitted_constraints=[],
            independent_validation=None,
            scenario_return_summary=None,
            sensitivity_analysis=None,
            missing_inputs=list(dict.fromkeys(missing_inputs)),
            warnings=list(dict.fromkeys(warnings)),
            allocation_summary=f"Allocation halted ({SolverStatus.INSUFFICIENT_DATA.value}): {message}",
            data_provenance={},
        )


farm_allocation_engine = FarmAllocationEngine()
