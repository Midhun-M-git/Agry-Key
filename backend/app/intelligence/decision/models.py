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


class ClimateObservationScope(str, Enum):
    """Distinguishes snapshot weather from multi-month growing-period climate evidence."""

    CURRENT_WEATHER = "CURRENT_WEATHER"
    HISTORICAL_SEASONAL_NORMAL = "HISTORICAL_SEASONAL_NORMAL"
    CROP_CYCLE_FORECAST = "CROP_CYCLE_FORECAST"
    UNSPECIFIED = "UNSPECIFIED"


class ObservationAreaScope(str, Enum):
    """Explicit area denominator semantics for per-hectare or total-farm water and budget inputs."""

    TOTAL_FARM = "total_farm"
    PER_TOTAL_FARM_HA = "per_total_farm_ha"
    PER_CULTIVATED_HA = "per_cultivated_ha"
    UNSPECIFIED = "unspecified"


class ReferenceVerificationStatus(str, Enum):
    """Indicates whether bibliographic section/page details were directly verified."""

    VERIFIED_DOCUMENT_AND_SECTION = "VERIFIED_DOCUMENT_AND_SECTION"
    DOCUMENT_VERIFIED_PAGE_UNVERIFIED = "DOCUMENT_VERIFIED_PAGE_UNVERIFIED"
    UNVERIFIED = "UNVERIFIED"


class SourceReferenceMetadata(BaseModel):
    """Detailed bibliographic & conversion traceability for agricultural parameters."""

    model_config = ConfigDict(frozen=True)

    document_title: str
    publisher: Optional[str] = None
    publication_edition_or_year: Optional[str] = None
    section_or_table: Optional[str] = None
    page_number: Optional[str] = None
    url: Optional[str] = None
    verification_status: ReferenceVerificationStatus = (
        ReferenceVerificationStatus.DOCUMENT_VERIFIED_PAGE_UNVERIFIED
    )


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
    original_value: Optional[Any] = None
    original_unit: Optional[str] = None
    conversion_method: Optional[str] = None
    source_metadata: Optional[SourceReferenceMetadata] = None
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
    source_id: Optional[str] = None,
    region: Optional[str] = None,
    applicable_season: Optional[str] = None,
    source_metadata: Optional[SourceReferenceMetadata] = None,
    notes: Optional[str] = None,
) -> ProvenanceObservation[Any]:
    """Helper constructing an explicit unavailable ProvenanceObservation."""
    u = unit.value if isinstance(unit, CanonicalUnit) else str(unit)
    return ProvenanceObservation(
        value=None,
        unit=u,
        source=source,
        source_id=source_id,
        region=region,
        applicable_season=applicable_season,
        data_quality=DataQuality.UNAVAILABLE,
        missing_status=missing_status,
        source_metadata=source_metadata,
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
    """Volumetric & qualitative total crop water demand specification (strictly m3/ha).

    Explicitly represents TOTAL crop water demand (ETc / wetland field demand), which must NOT
    be assumed equal to net irrigation requirement without subtracting effective rainfall and soil moisture.
    """

    model_config = ConfigDict(frozen=True)

    qualitative_demand: Literal["HIGH", "MEDIUM", "LOW"]
    irrigation_essential: bool
    total_crop_water_demand_m3_per_ha: ProvenanceObservation[float]
    min_total_water_m3_per_ha: Optional[float] = Field(default=None, gt=0.0)
    max_total_water_m3_per_ha: Optional[float] = Field(default=None, gt=0.0)
    min_water_range_observation: Optional[ProvenanceObservation[float]] = None
    max_water_range_observation: Optional[ProvenanceObservation[float]] = None
    rainfall_optimal_mm: Tuple[float, float]
    rainfall_tolerable_mm: Tuple[float, float]
    notes: Optional[str] = None

    @property
    def water_requirement_m3_per_ha(self) -> ProvenanceObservation[float]:
        return self.total_crop_water_demand_m3_per_ha

    @property
    def min_water_m3_per_ha(self) -> Optional[float]:
        return self.min_total_water_m3_per_ha

    @property
    def max_water_m3_per_ha(self) -> Optional[float]:
        return self.max_total_water_m3_per_ha


class WaterBalanceBreakdown(BaseModel):
    """Separates crop water demand, rainfall/soil offsets, net irrigation need, and farm supply."""

    model_config = ConfigDict(frozen=True)

    total_crop_water_demand_m3_per_ha: ProvenanceObservation[float]
    effective_rainfall_m3_per_ha: ProvenanceObservation[float]
    soil_moisture_contribution_m3_per_ha: ProvenanceObservation[float]
    actual_irrigation_requirement_m3_per_ha: ProvenanceObservation[float]
    available_irrigation_water_m3: ProvenanceObservation[float]
    gross_zero_rain_upper_bound_m3_per_ha: Optional[float] = None
    calculation_notes: Optional[str] = None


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
    min_viable_area_ha: ProvenanceObservation[float] = Field(
        default_factory=lambda: missing_observation(
            unit=CanonicalUnit.HECTARE.value,
            missing_status=MissingDataStatus.UNVERIFIED_IN_LITERATURE,
            notes="Verified biological/technical minimum viable area not established in catalog.",
        )
    )
    recommended_min_area_ha: ProvenanceObservation[float]
    source_ids: Tuple[str, ...] = Field(default_factory=tuple)
    source_citations: Tuple[str, ...] = Field(default_factory=tuple)

    @property
    def min_recommended_area_ha(self) -> float:
        if self.recommended_min_area_ha.value is not None:
            return self.recommended_min_area_ha.value
        return 0.0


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
    """Canonical farm land availability and farmer area preferences in hectares."""

    model_config = ConfigDict(frozen=True)

    total_available_ha: ProvenanceObservation[float]
    irrigable_ha: Optional[ProvenanceObservation[float]] = None
    farmer_preferred_area_ha: Optional[float] = Field(default=None, gt=0.0)
    farmer_min_viable_area_ha: Optional[float] = Field(default=None, gt=0.0)

    @model_validator(mode="after")
    def validate_positive_land(self) -> "LandAvailability":
        if self.total_available_ha.value is not None and self.total_available_ha.value <= 0:
            raise ValueError("total_available_ha must be greater than zero when provided.")
        return self


class WaterAvailability(BaseModel):
    """Canonical farm water availability separating irrigation supply, rainfall, and soil moisture."""

    model_config = ConfigDict(frozen=True)

    irrigation_available: ProvenanceObservation[bool]
    water_source: Optional[str] = None
    water_budget_enforced: bool = False
    water_area_scope: ObservationAreaScope = ObservationAreaScope.UNSPECIFIED
    available_water_m3: ProvenanceObservation[float] = Field(
        default_factory=lambda: missing_observation(
            unit=CanonicalUnit.CUBIC_METRE,
            missing_status=MissingDataStatus.NOT_PROVIDED,
            notes="Optional volumetric irrigation water cap (m3) not configured.",
        )
    )
    effective_rainfall_m3_per_ha: ProvenanceObservation[float] = Field(
        default_factory=lambda: missing_observation(
            unit=CanonicalUnit.CUBIC_METRE_PER_HA,
            missing_status=MissingDataStatus.NOT_PROVIDED,
            notes="Effective crop-cycle rainfall contribution (m3/ha) not provided.",
        )
    )
    soil_moisture_contribution_m3_per_ha: ProvenanceObservation[float] = Field(
        default_factory=lambda: missing_observation(
            unit=CanonicalUnit.CUBIC_METRE_PER_HA,
            missing_status=MissingDataStatus.NOT_PROVIDED,
            notes="Initial available soil moisture contribution (m3/ha) not provided.",
        )
    )

    @property
    def is_water_budget_configured(self) -> bool:
        return self.water_budget_enforced or self.available_water_m3.is_available


class BudgetConstraint(BaseModel):
    """Canonical working-capital budget constraint in INR (optional unless configured/enforced)."""

    model_config = ConfigDict(frozen=True)

    enforced: bool = False
    budget_area_scope: ObservationAreaScope = ObservationAreaScope.UNSPECIFIED
    available_budget_inr: ProvenanceObservation[float] = Field(
        default_factory=lambda: missing_observation(
            unit=CanonicalUnit.INR,
            missing_status=MissingDataStatus.NOT_PROVIDED,
            notes="Working-capital budget limit (INR) not provided.",
        )
    )

    @property
    def is_configured(self) -> bool:
        return self.enforced or self.available_budget_inr.is_available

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


class ClimateWindowInput(BaseModel):
    """Scoped climate observation (instantaneous current weather vs seasonal normal vs forecast)."""

    model_config = ConfigDict(frozen=True)

    scope: ClimateObservationScope
    temperature_c: Optional[float] = Field(default=None, ge=-10.0, le=60.0)
    rainfall_mm: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    period_label: Optional[str] = None
    source: Optional[str] = None
    observation_date: Optional[date] = None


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
    budget: Optional[BudgetConstraint] = None
    risk_preference: FarmerRiskPreference = Field(default_factory=FarmerRiskPreference)

    soil_type: Optional[str] = None
    soil_ph: Optional[float] = Field(default=None, ge=0.0, le=14.0)
    nitrogen_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    phosphorus_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    potassium_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=3000.0)
    organic_carbon_pct: Optional[float] = Field(default=None, ge=0.0, le=15.0)
    drainage: Optional[str] = None
    # Explicit scoped climate observations (preferred)
    current_weather: Optional[ClimateWindowInput] = None
    seasonal_climate_normal: Optional[ClimateWindowInput] = None
    crop_cycle_forecast: Optional[ClimateWindowInput] = None
    # Legacy unscoped inputs (treated conservatively as UNSPECIFIED/current unless scope given)
    rainfall_mm: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    temperature_c: Optional[float] = Field(default=None, ge=-10.0, le=60.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    climate_observation_scope: Optional[ClimateObservationScope] = None
    use_regional_soil_estimate: bool = False
    soil_data_quality: Optional[DataQuality] = None
    soil_source: Optional[str] = None
    soil_evidence_type: Optional[str] = None
    soil_observation_date: Optional[str] = None
    soil_retrieved_at: Optional[str] = None
    soil_geographic_scope: Optional[str] = None
    soil_confidence: Optional[str] = None
    soil_limitations: Optional[List[str]] = None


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
    region_verification: Literal["VERIFIED", "UNVERIFIED"] = "VERIFIED"
    region: str = ""
    feasible_max_area_ha: Optional[float] = None
    water_balance: Optional[WaterBalanceBreakdown] = None
    hard_failures: List[ConstraintEvaluation] = Field(default_factory=list)
    conditional_requirements: List[ConstraintEvaluation] = Field(default_factory=list)
    passed_constraints: List[ConstraintEvaluation] = Field(default_factory=list)
    unknown_constraints: List[ConstraintEvaluation] = Field(default_factory=list)
    configured_constraints: List[str] = Field(default_factory=list)
    optional_unconfigured_constraints: List[str] = Field(default_factory=list)
    missing_inputs: List[str] = Field(default_factory=list)
    reasons: List[str] = Field(default_factory=list)
    suitability_score: Optional[float] = None
    suitability_grade: Optional[str] = None
    evidence_confidence: str = "INSUFFICIENT"
    data_provenance: Dict[str, Any] = Field(default_factory=dict)
    engine_version: str = "feasibility-v1.1"
