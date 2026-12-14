"""Domain and output schemas for Milestone 4: LP/MILP Farm Land Allocation Engine.

Defines strongly typed canonical models with explicit units (ha, INR, INR/ha, m3, m3/ha, %)
for HiGHS LP/MILP allocation results, omitted/enforced constraints, independent validation,
and scenario sensitivity outputs.
"""

from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.intelligence.decision.models import ObservationAreaScope

ALLOCATION_ENGINE_VERSION = "allocation-v1.0"
AREA_SOLVER_TOLERANCE = 1e-5
CONSTRAINT_SOLVER_TOLERANCE = 1e-3


class SolverStatus(str, Enum):
    OPTIMAL = "OPTIMAL"
    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNBOUNDED = "UNBOUNDED"
    TIME_LIMIT = "TIME_LIMIT"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    SOLVER_ERROR = "SOLVER_ERROR"


class SolverMethod(str, Enum):
    HIGHS_LP = "scipy.optimize.linprog(highs)"
    HIGHS_MILP = "scipy.optimize.milp(highs)"
    NOT_INVOKED = "not_invoked"


class ResourceLimitSpec(BaseModel):
    """Normalized resource limit distinguishing total-farm pools vs per-cultivated-hectare allowances."""

    model_config = ConfigDict(frozen=True)

    scope: Literal["total_farm", "per_cultivated_ha"]
    value: float = Field(ge=0.0)
    unit: str
    area_scope_source: ObservationAreaScope = ObservationAreaScope.TOTAL_FARM
    basis_note: str = ""


class CropAreaBound(BaseModel):
    """Explicit caller-provided or verified agronomic crop area bounds in hectares."""

    model_config = ConfigDict(frozen=True)

    min_area_ha: Optional[float] = Field(default=None, ge=0.0)
    max_area_ha: Optional[float] = Field(default=None, gt=0.0)
    must_plant: bool = False
    source: str = "Explicit farmer/system area preference"

    @model_validator(mode="after")
    def _validate_bounds(self) -> "CropAreaBound":
        if (
            self.min_area_ha is not None
            and self.max_area_ha is not None
            and self.min_area_ha > self.max_area_ha
        ):
            raise ValueError(
                f"min_area_ha ({self.min_area_ha}) cannot exceed max_area_ha ({self.max_area_ha})."
            )
        return self


class CropAllocationItem(BaseModel):
    """Allocation decision and unit-explicit economic/resource breakdown for one eligible crop."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    canonical_market_name: str
    feasibility_status: str
    mcda_rank: Optional[int] = Field(default=None, ge=1)
    mcda_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    mcda_evidence_quality: Optional[str] = None

    allocated_area_ha: float = Field(ge=0.0)
    allocated_pct_of_farm: float = Field(ge=0.0)
    area_unit: str = "ha"
    selected_binary_y: Optional[int] = Field(default=None, ge=0, le=1)
    must_plant: bool = False
    applied_min_area_ha: float = Field(default=0.0, ge=0.0)
    applied_max_area_ha: float = Field(ge=0.0)
    min_area_basis: Optional[str] = None
    recommended_min_area_display_ha: Optional[float] = Field(default=None, ge=0.0)
    recommended_min_area_display_note: Optional[str] = None

    cropping_intensity: float = Field(default=1.0, ge=0.0)
    cropping_intensity_basis: Optional[str] = None
    duration_days: Optional[float] = Field(default=None, gt=0.0)
    is_perennial: bool = False
    active_seasons: List[str] = Field(default_factory=list)
    expected_net_return_per_cycle_per_ha_inr: Optional[float] = None

    expected_net_return_per_ha_inr: float
    expected_total_net_return_inr: float
    return_unit: str = "INR/ha"

    cultivation_cost_per_ha_inr: float = Field(ge=0.0)
    total_cultivation_cost_inr: float = Field(ge=0.0)
    cost_unit: str = "INR/ha"

    net_irrigation_requirement_m3_per_ha: Optional[float] = Field(default=None, ge=0.0)
    total_irrigation_water_m3: Optional[float] = Field(default=None, ge=0.0)
    water_unit: str = "m3/ha"

    conservative_total_net_return_inr: Optional[float] = None
    optimistic_total_net_return_inr: Optional[float] = None

    forecast_status: str
    forecast_model_version: Optional[str] = None
    portfolio_dependent: bool = False
    portfolio_dependency_reasons: List[str] = Field(default_factory=list)
    allocation_explanation: str
    data_provenance: Dict[str, Any] = Field(default_factory=dict)


class ExcludedAllocationCrop(BaseModel):
    """Crop forced to 0.0 ha or excluded from primary optimization with explicit reasons."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    feasibility_status: str
    allocated_area_ha: float = 0.0
    area_unit: str = "ha"
    exclusion_category: Literal[
        "INFEASIBLE",
        "INSUFFICIENT_DATA",
        "CONDITIONAL_SEPARATED",
        "MISSING_FINANCIAL_RETURN",
        "MISSING_COST",
        "MISSING_VERIFIED_WATER",
        "MISSING_DURATION",
        "MISSING_MIN_VIABLE_AREA",
        "NON_POSITIVE_MARGIN",
        "INCOMPATIBLE_UNIT",
    ]
    reasons: List[str] = Field(default_factory=list)
    missing_inputs: List[str] = Field(default_factory=list)


class AllocationConstraintSummary(BaseModel):
    """Status of one domain resource/policy constraint in the LP/MILP formulation."""

    model_config = ConfigDict(frozen=True)

    constraint_name: str
    enforced: bool
    unit: str
    area_scope: Optional[str] = None
    limit_value: Optional[float] = None
    used_value: Optional[float] = None
    slack_value: Optional[float] = None
    utilization_pct: Optional[float] = None
    omission_reason: Optional[str] = None
    notes: Optional[str] = None


class IndependentConstraintCheck(BaseModel):
    """Post-solve independent mathematical verification of a single constraint."""

    model_config = ConfigDict(frozen=True)

    check_name: str
    passed: bool
    enforced: bool
    recomputed_lhs: float
    limit_rhs: Optional[float] = None
    unit: str
    tolerance: float
    detail: str


class IndependentValidationReport(BaseModel):
    """Independent post-solve recomputation verifying every constraint and the objective."""

    model_config = ConfigDict(frozen=True)

    is_valid: bool
    tolerance_area_ha: float = AREA_SOLVER_TOLERANCE
    tolerance_resource: float = CONSTRAINT_SOLVER_TOLERANCE
    recomputed_allocated_area_ha: float = Field(ge=0.0)
    recomputed_unused_area_ha: float
    recomputed_total_cost_inr: float = Field(ge=0.0)
    recomputed_total_water_m3: Optional[float] = Field(default=None, ge=0.0)
    recomputed_expected_net_return_inr: float
    solver_reported_objective_inr: Optional[float] = None
    objective_difference_inr: Optional[float] = None
    checks: List[IndependentConstraintCheck] = Field(default_factory=list)
    violations: List[str] = Field(default_factory=list)


class AllocationScenarioSummary(BaseModel):
    """Post-hoc evaluation of allocated areas under existing conservative/expected/optimistic prices/yields."""

    model_config = ConfigDict(frozen=True)

    available: bool
    crops_with_scenarios: int = 0
    crops_without_scenarios: int = 0
    conservative_total_net_return_inr: Optional[float] = None
    expected_total_net_return_inr: Optional[float] = None
    optimistic_total_net_return_inr: Optional[float] = None
    disclaimer: str = (
        "Scenario return range reflects discrete FinancialDecisionService historical/validated scenarios "
        "over the fixed allocation — NOT a probability distribution, confidence interval, or guaranteed worst case."
    )


class AllocationSensitivityResult(BaseModel):
    """Re-solved LP/MILP outcome under a deterministic parameter scenario."""

    model_config = ConfigDict(frozen=True)

    scenario_name: str
    description: str
    solver_status: SolverStatus
    farm_area_ha: float = Field(ge=0.0)
    allocated_area_ha: float = Field(ge=0.0)
    unused_area_ha: float = Field(ge=0.0)
    expected_net_return_inr: Optional[float] = None
    allocations_by_crop_ha: Dict[str, float] = Field(default_factory=dict)
    area_changes_from_baseline_ha: Dict[str, float] = Field(default_factory=dict)
    objective_delta_inr: Optional[float] = None
    warnings: List[str] = Field(default_factory=list)


class AllocationSensitivityReport(BaseModel):
    """Aggregated deterministic sensitivity results across verified constraints and financial scenarios."""

    model_config = ConfigDict(frozen=True)

    baseline_objective_inr: Optional[float] = None
    scenario_count: int = 0
    scenarios: List[AllocationSensitivityResult] = Field(default_factory=list)
    omitted_scenarios: List[str] = Field(default_factory=list)
    disclaimer: str = (
        "Deterministic scenario re-solves vary verified inputs or scenario returns to test structural robustness; "
        "they do not assign occurrence probabilities."
    )


class FarmAllocationResponse(BaseModel):
    """Top-level response for Milestone 4 LP/MILP farm land allocation."""

    model_config = ConfigDict(frozen=True)

    allocation_engine_version: str = ALLOCATION_ENGINE_VERSION
    solver_name: str = "SciPy HiGHS"
    solver_method: SolverMethod
    solver_status: SolverStatus
    solver_message: str
    solver_runtime_ms: float = Field(ge=0.0)
    uses_binary_variables: bool = False
    is_conditional_scenario: bool = False
    uses_portfolio_blending: bool = False

    objective_basis: Literal["INR_per_ha_per_year", "INR_per_ha_per_cycle"] = "INR_per_ha_per_year"
    objective_definition: str = (
        "Maximize sum_i (x_i * expected_net_return_per_ha_inr_i) [INR/ha/year via cropping_intensity] "
        "subject to verified season-indexed land, budget, water, and area bounds "
        "(model optimum only — does not guarantee real-world profit)."
    )
    objective_value_inr: Optional[float] = None
    season_land_usage_ha: Dict[str, float] = Field(default_factory=dict)

    farm_area_ha: float = Field(ge=0.0)
    farm_area_unit: str = "ha"
    allocated_area_ha: float = Field(ge=0.0)
    unused_area_ha: float = Field(ge=0.0)
    total_cultivation_cost_inr: float = Field(ge=0.0)
    total_irrigation_water_m3: Optional[float] = Field(default=None, ge=0.0)
    water_optimization_available: bool = False
    budget_optimization_enforced: bool = False

    crop_allocations: List[CropAllocationItem] = Field(default_factory=list)
    excluded_crops: List[ExcludedAllocationCrop] = Field(default_factory=list)
    conditional_crops_separated: List[ExcludedAllocationCrop] = Field(default_factory=list)

    enforced_constraints: List[AllocationConstraintSummary] = Field(default_factory=list)
    omitted_constraints: List[AllocationConstraintSummary] = Field(default_factory=list)

    independent_validation: Optional[IndependentValidationReport] = None
    scenario_return_summary: Optional[AllocationScenarioSummary] = None
    sensitivity_analysis: Optional[AllocationSensitivityReport] = None

    missing_inputs: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    allocation_summary: str
    data_provenance: Dict[str, Any] = Field(default_factory=dict)
    disclaimer: str = (
        "Allocation maximizes modeled expected net return from verified/available inputs under stated assumptions. "
        "An OPTIMAL solver status reflects only the mathematical model, not guaranteed yield, price, or profit."
    )
