"""Strongly Typed Canonical Domain & Provenance Models (Milestones 1 & 2).

Every important agricultural and financial input tracks its canonical unit, source,
region, applicable season, freshness date, data quality, and explicit missing status.
Missing data is NEVER silently replaced with zero.
"""

from datetime import date
from enum import Enum
import math
from typing import Any, Dict, Generic, List, Literal, Optional, Tuple, TypeVar
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.intelligence.constants import DataQuality
from app.intelligence.decision.units import CanonicalUnit

T = TypeVar("T")


class MissingDataStatus(str, Enum):
    """Explicit classification when a required or optional value is absent or unusable."""

    AVAILABLE = "AVAILABLE"
    NOT_PROVIDED = "NOT_PROVIDED"
    UNVERIFIED_IN_LITERATURE = "UNVERIFIED_IN_LITERATURE"
    UNIT_INCOMPATIBLE = "UNIT_INCOMPATIBLE"
    COMPOSITE_UNSPECIFIED = "COMPOSITE_UNSPECIFIED"
    NO_LIVE_OBSERVATION = "NO_LIVE_OBSERVATION"


class FeasibilityStatus(str, Enum):
    """Deterministic crop feasibility verdict."""

    FEASIBLE = "FEASIBLE"
    CONDITIONALLY_FEASIBLE = "CONDITIONALLY_FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"


class ConstraintCategory(str, Enum):
    """Distinguishes hard biological/physical rejections from management conditions and data gaps."""

    HARD_CONSTRAINT = "HARD_CONSTRAINT"
    SOFT_PREFERENCE = "SOFT_PREFERENCE"
    RESOURCE_LIMIT = "RESOURCE_LIMIT"
    MISSING_EVIDENCE = "MISSING_EVIDENCE"


class RiskPreferenceLevel(str, Enum):
    """Farmer risk posture for later risk-aware allocation & scenario ranking."""

    CONSERVATIVE = "CONSERVATIVE"
    BALANCED = "BALANCED"
    AGGRESSIVE = "AGGRESSIVE"


class ProvenanceObservation(BaseModel, Generic[T]):
    """Generic provenance-tagged observation preventing silent missing-to-zero substitution."""

    model_config = ConfigDict(frozen=True)

    value: Optional[T] = None
    unit: str
    source: Optional[str] = None
    source_id: Optional[str] = None
    region: Optional[str] = None
    applicable_season: Optional[str] = None
    observation_date: Optional[date] = None
    data_quality: DataQuality = DataQuality.UNAVAILABLE
    missing_status: MissingDataStatus = MissingDataStatus.NOT_PROVIDED
    notes: Optional[str] = None

    @model_validator(mode="after")
    def validate_value_and_status_consistency(self) -> "ProvenanceObservation[T]":
        if self.value is None:
            if self.missing_status == MissingDataStatus.AVAILABLE:
                raise ValueError(
                    "ProvenanceObservation with value=None cannot have missing_status=AVAILABLE."
                )
        else:
            if isinstance(self.value, float) and not math.isfinite(self.value):
                raise ValueError(f"Numeric observation must be finite, got {self.value}.")
            if self.missing_status != MissingDataStatus.AVAILABLE:
                raise ValueError(
                    "ProvenanceObservation with a concrete value must use missing_status=AVAILABLE."
                )
        return self

    @property
    def is_available(self) -> bool:
        return self.value is not None and self.missing_status == MissingDataStatus.AVAILABLE


def missing_observation(
    *,
    unit: str | CanonicalUnit,
    missing_status: MissingDataStatus = MissingDataStatus.NOT_PROVIDED,
    source: Optional[str] = None,
    region: Optional[str] = None,
    applicable_season: Optional[str] = None,
    notes: Optional[str] = None,
) -> ProvenanceObservation[Any]:
    """Helper constructing an explicit unavailable ProvenanceObservation."""
    u = unit.value if isinstance(unit, CanonicalUnit) else str(unit)
    return ProvenanceObservation(
        value=None,
        unit=u,
        source=source,
        region=region,
        applicable_season=applicable_season,
        data_quality=DataQuality.UNAVAILABLE,
        missing_status=missing_status,
        notes=notes,
    )


class CropSeasonSpec(BaseModel):
    """Season & verified planting/harvest window specification for a crop."""

    model_config = ConfigDict(frozen=True)

    season_name: str
    suitability_tier: Literal["PRIMARY", "SECONDARY"]
    planting_months: Optional[Tuple[int, ...]] = None
    harvest_months: Optional[Tuple[int, ...]] = None
    source: str
    region: str = "Kerala"
    notes: Optional[str] = None

    @field_validator("planting_months", "harvest_months")
    @classmethod
    def validate_months(cls, v: Optional[Tuple[int, ...]]) -> Optional[Tuple[int, ...]]:
        if v is not None:
            for m in v:
                if m < 1 or m > 12:
                    raise ValueError(f"Month must be between 1 and 12, got {m}.")
        return v


class SoilSuitabilitySpec(BaseModel):
    """Soil compatibility envelope grounded in KAU Package of Practices & ICAR."""

    model_config = ConfigDict(frozen=True)

    preferred_soils: Tuple[str, ...]
    tolerable_soils: Tuple[str, ...]
    ph_optimal: Tuple[float, float]
    ph_tolerable: Tuple[float, float]
    nutrient_demand: Literal["HIGH", "MEDIUM", "LOW"]
    drainage_preference: Literal["WELL_DRAINED", "MODERATE", "SUBMERGENCE_TOLERANT"]
    acidity_management_note: str
    source: str
    region: str = "Kerala"


class WaterRequirementSpec(BaseModel):
    """Volumetric & qualitative crop water demand specification (strictly m3/ha)."""

    model_config = ConfigDict(frozen=True)

    qualitative_demand: Literal["HIGH", "MEDIUM", "LOW"]
    irrigation_essential: bool
    water_requirement_m3_per_ha: ProvenanceObservation[float]
    min_water_m3_per_ha: Optional[float] = Field(default=None, gt=0.0)
    max_water_m3_per_ha: Optional[float] = Field(default=None, gt=0.0)
    rainfall_optimal_mm: Tuple[float, float]
    rainfall_tolerable_mm: Tuple[float, float]
    notes: Optional[str] = None


class ExpectedYieldSpec(BaseModel):
    """Standardized expected yield specification in tonnes/hectare."""

    model_config = ConfigDict(frozen=True)

    expected_yield_t_ha: ProvenanceObservation[float]
    min_t_ha: Optional[float] = Field(default=None, gt=0.0)
    max_t_ha: Optional[float] = Field(default=None, gt=0.0)
    sufficiency: Literal["SUFFICIENT", "PARTIAL", "INSUFFICIENT"]
    notes: Optional[str] = None


class CultivationCostObservation(BaseModel):
    """Standardized cultivation cost specification in INR and INR/hectare."""

    model_config = ConfigDict(frozen=True)

    cost_per_ha_inr: ProvenanceObservation[float]
    total_cost_inr: ProvenanceObservation[float]
    completeness_status: Literal["complete", "partial", "unavailable"]
    missing_categories: List[str] = Field(default_factory=list)
    includes_scale_of_finance_estimate: bool = False


class MarketObservationSpec(BaseModel):
    """Observed mandi price specification normalized to INR/tonne where mass-compatible."""

    model_config = ConfigDict(frozen=True)

    commodity: str
    price_inr_per_tonne: ProvenanceObservation[float]
    original_price: Optional[float] = None
    original_unit: Optional[str] = None
    mandi_name: Optional[str] = None
    district: Optional[str] = None
    distinct_observation_dates: int = 0
    volatility_cv: Optional[float] = None


class ForecastResultSpec(BaseModel):
    """Harvest-horizon price forecast specification normalized to INR/tonne."""

    model_config = ConfigDict(frozen=True)

    status: Literal["available", "unavailable"]
    expected_price_inr_per_tonne: ProvenanceObservation[float]
    lower_bound_inr_per_tonne: Optional[float] = None
    upper_bound_inr_per_tonne: Optional[float] = None
    model_name: Optional[str] = None
    model_version: Optional[str] = None
    deployment_status: Optional[str] = None
    horizon_days: Optional[int] = Field(default=None, gt=0)
    limitations: List[str] = Field(default_factory=list)


class CropAgronomicRequirements(BaseModel):
    """Complete agronomic constraints and tolerances for a crop."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    canonical_market_name: str
    category: str
    region_scope: str = "Kerala / Palakkad"
    is_perennial: bool = False
    is_composite_group: bool = False
    soil_suitability: SoilSuitabilitySpec
    water_requirement: WaterRequirementSpec
    season_specs: List[CropSeasonSpec] = Field(default_factory=list)
    suitable_seasons: Tuple[str, ...]
    secondary_seasons: Tuple[str, ...]
    temp_optimal_c: Tuple[float, float]
    temp_tolerable_c: Tuple[float, float]
    humidity_optimal_pct: Tuple[float, float]
    duration_days: ProvenanceObservation[int]
    duration_days_min: Optional[int] = Field(default=None, gt=0)
    duration_days_max: Optional[int] = Field(default=None, gt=0)
    min_recommended_area_ha: float = Field(gt=0.0)
    source_ids: Tuple[str, ...] = Field(default_factory=tuple)
    source_citations: Tuple[str, ...] = Field(default_factory=tuple)


class Crop(BaseModel):
    """Unified canonical Crop domain entity combining agronomic and economic records."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    canonical_market_name: str
    category: str
    region: str
    agronomic_requirements: CropAgronomicRequirements
    expected_yield: ExpectedYieldSpec
    cultivation_cost: Optional[CultivationCostObservation] = None
    market_observation: Optional[MarketObservationSpec] = None
    forecast_result: Optional[ForecastResultSpec] = None
    data_version: str = "kerala-palakkad-v1"


class LandAvailability(BaseModel):
    """Canonical farm land availability in hectares."""

    model_config = ConfigDict(frozen=True)

    total_available_ha: ProvenanceObservation[float]
    irrigable_ha: Optional[ProvenanceObservation[float]] = None

    @model_validator(mode="after")
    def validate_positive_land(self) -> "LandAvailability":
        if self.total_available_ha.value is not None and self.total_available_ha.value <= 0:
            raise ValueError("total_available_ha must be greater than zero when provided.")
        return self


class WaterAvailability(BaseModel):
    """Canonical farm water availability (irrigation capability + optional m3 budget)."""

    model_config = ConfigDict(frozen=True)

    irrigation_available: ProvenanceObservation[bool]
    water_source: Optional[str] = None
    available_water_m3: ProvenanceObservation[float]


class BudgetConstraint(BaseModel):
    """Canonical working-capital budget constraint in INR."""

    model_config = ConfigDict(frozen=True)

    available_budget_inr: ProvenanceObservation[float]

    @model_validator(mode="after")
    def validate_non_negative_budget(self) -> "BudgetConstraint":
        if self.available_budget_inr.value is not None and self.available_budget_inr.value < 0:
            raise ValueError("available_budget_inr cannot be negative.")
        return self


class FarmerRiskPreference(BaseModel):
    """Farmer risk preference configuration."""

    model_config = ConfigDict(frozen=True)

    preference: RiskPreferenceLevel = RiskPreferenceLevel.BALANCED
    max_acceptable_loss_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)


class FarmProfileSpec(BaseModel):
    """Canonical farm profile and decision context used by Feasibility and Allocation engines."""

    model_config = ConfigDict(frozen=True)

    farmer_profile_id: Optional[int] = Field(default=None, gt=0)
    state: str = Field(default="Kerala", min_length=1)
    district: str = Field(default="Palakkad", min_length=1)
    taluk: Optional[str] = None
    season: Optional[str] = None
    planting_month: Optional[int] = Field(default=None, ge=1, le=12)
    max_duration_days: Optional[int] = Field(default=None, gt=0, le=1825)
    land: LandAvailability
    water: WaterAvailability
    budget: BudgetConstraint
    risk_preference: FarmerRiskPreference = Field(default_factory=FarmerRiskPreference)

    soil_type: Optional[str] = None
    soil_ph: Optional[float] = Field(default=None, ge=0.0, le=14.0)
    nitrogen_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    phosphorus_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    potassium_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=3000.0)
    organic_carbon_pct: Optional[float] = Field(default=None, ge=0.0, le=15.0)
    drainage: Optional[str] = None
    rainfall_mm: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    temperature_c: Optional[float] = Field(default=None, ge=-10.0, le=60.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    use_regional_soil_estimate: bool = False


class ConstraintEvaluation(BaseModel):
    """Structured explanation for a single evaluated constraint or missing input."""

    model_config = ConfigDict(frozen=True)

    constraint_name: str
    category: ConstraintCategory
    outcome: Literal["PASS", "CONDITIONAL", "FAIL", "UNKNOWN"]
    reason: str
    observed_value: Optional[Any] = None
    threshold: Optional[Any] = None
    unit: Optional[str] = None
    source: Optional[str] = None


class CropFeasibilityResult(BaseModel):
    """Deterministic feasibility output separating hard rejections, conditions, and gaps."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    status: FeasibilityStatus
    feasible_max_area_ha: Optional[float] = None
    hard_failures: List[ConstraintEvaluation] = Field(default_factory=list)
    conditional_requirements: List[ConstraintEvaluation] = Field(default_factory=list)
    passed_constraints: List[ConstraintEvaluation] = Field(default_factory=list)
    missing_inputs: List[str] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)
    suitability_score: Optional[float] = None
    suitability_grade: Optional[str] = None
    evidence_confidence: str = "INSUFFICIENT"
    data_provenance: Dict[str, Any] = Field(default_factory=dict)
    engine_version: str = "feasibility-v1.0"
