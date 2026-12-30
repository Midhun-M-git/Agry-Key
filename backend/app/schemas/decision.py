"""Versioned API DTO schemas for Agry-Key Phase 2 Decision Planning.

Defines strict Pydantic v2 request and response contracts for combining
Milestone 1-4 crop feasibility, MCDA ranking, and HiGHS LP/MILP farm land allocation
without reimplementing engine mathematics or silently fabricating missing inputs.
"""

from datetime import date
import math
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.intelligence.constants import DataQuality
from app.intelligence.decision.allocation_models import FarmAllocationResponse
from app.intelligence.decision.models import (
    ClimateObservationScope,
    ObservationAreaScope,
    ProvenanceObservation,
    RiskPreferenceLevel,
)
from app.intelligence.decision.ranking_models import (
    CropRankingResponse,
    MCDAWeightConfig,
)
from app.intelligence.decision.units import (
    UnitConversionError,
    area_to_hectares,
    cost_to_inr_per_ha,
    price_to_inr_per_tonne,
    resolve_water_supply_observation,
)
from app.schemas.crop_advice import CropAdviceAvailability
from app.services.agricultural_data_service import agricultural_data_service
from app.services.cultivation_cost_service import COST_CATEGORIES, normalize_cost_category

DECISION_API_SCHEMA_VERSION = "decision-api-v1.0"
KNOWN_PRICE_ONLY_CROP_IDS = frozenset({"cotton", "maize", "pulses", "wheat"})

# Explicit API-to-downstream unit mappings so accepted DTO units match downstream M1/M4/M5 services cleanly.
SUPPORTED_COST_UNIT_MAP: Dict[str, str] = {
    "inr/ha": "INR/hectare",
    "inr/hectare": "INR/hectare",
    "rs/ha": "INR/hectare",
    "rs/hectare": "INR/hectare",
    "inr/acre": "INR/acre",
    "rs/acre": "INR/acre",
    "total_inr": "TOTAL_INR",
    "inr": "TOTAL_INR",
    "total": "TOTAL_INR",
}

SUPPORTED_PRICE_OVERRIDE_UNIT_MAP: Dict[str, str] = {
    "tonne": "tonne",
    "ton": "tonne",
    "metric ton": "tonne",
    "inr/t": "tonne",
    "inr/tonne": "tonne",
    "inr/ton": "tonne",
    "quintal": "quintal",
    "qtl": "quintal",
    "100kg": "quintal",
    "inr/quintal": "quintal",
    "inr/qtl": "quintal",
    "kg": "kg",
    "kilogram": "kg",
    "inr/kg": "kg",
}


def canonicalize_cost_unit(unit: str) -> str:
    """Maps curated cost unit inputs to exact CultivationCostService unit identifiers."""
    key = (unit or "").strip().lower().replace("₹/", "inr/").replace(" ", "")
    mapped = SUPPORTED_COST_UNIT_MAP.get(key)
    if mapped is None:
        raise ValueError(
            f"Unsupported cultivation cost unit '{unit}'. "
            "Supported units: TOTAL_INR, INR, INR/acre, INR/ha, INR/hectare."
        )
    return mapped


def canonicalize_price_override_unit(unit: str) -> str:
    """Maps curated price unit inputs to FinancialDecisionService mass-unit identifiers."""
    key = (unit or "").strip().lower().replace("₹/", "inr/").replace("rs/", "inr/")
    mapped = SUPPORTED_PRICE_OVERRIDE_UNIT_MAP.get(key)
    if mapped is None:
        raise ValueError(
            f"Unsupported market price unit '{unit}'. "
            "Supported units: INR/tonne, INR/quintal, INR/kg, tonne, quintal, kg."
        )
    return mapped


def _ensure_finite(value: Optional[float], field_name: str) -> Optional[float]:
    if value is not None and not math.isfinite(value):
        raise ValueError(f"{field_name} must be a finite number.")
    return value


def _normalize_crop_identifier(crop_key: str) -> str:
    profile = agricultural_data_service.get_crop_profile(crop_key)
    if profile is None:
        normalized = crop_key.strip().lower().replace(" ", "_")
        if normalized in KNOWN_PRICE_ONLY_CROP_IDS:
            return normalized
        supported = ", ".join(p.crop_id for p in agricultural_data_service.list_supported_crops())
        raise ValueError(f"Unsupported crop '{crop_key}'. Supported crops: {supported}.")
    return profile.crop_id


def _normalize_budget_unit_kind(unit: str) -> tuple[str, str]:
    u = (unit or "").strip().lower().replace("₹", "inr").replace("rs", "inr")
    if u in ("inr", "total", "inr/total"):
        return ("total", "INR")
    if u in ("inr/ha", "inr/hectare"):
        return ("per_ha", "INR/ha")
    raise ValueError(
        f"Unsupported budget_unit '{unit}'. Expected 'INR' (total farm) or 'INR/ha' (per hectare)."
    )


class SoilObservationInput(BaseModel):
    """Optional soil laboratory or regional observation with provenance metadata."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    soil_type: Optional[str] = Field(default=None, min_length=1, max_length=50)
    soil_ph: Optional[float] = Field(default=None, ge=0.0, le=14.0)
    nitrogen_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    phosphorus_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    potassium_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=3000.0)
    organic_carbon_pct: Optional[float] = Field(default=None, ge=0.0, le=15.0)
    drainage: Optional[str] = Field(default=None, min_length=1, max_length=40)
    use_regional_soil_estimate: bool = False
    source: Optional[str] = Field(default=None, max_length=1024)
    observation_date: Optional[date] = None
    data_quality: Optional[DataQuality] = None
    evidence_type: Optional[str] = Field(default=None, max_length=40)
    retrieved_at: Optional[str] = Field(default=None, max_length=64)
    spatial_resolution: Optional[str] = Field(default=None, max_length=80)
    geographic_scope: Optional[str] = Field(default=None, max_length=120)
    confidence: Optional[str] = Field(default=None, max_length=32)
    limitations: Optional[List[str]] = None


class ClimateObservationInput(BaseModel):
    """Typed climate observation window separating current weather, normals, and forecasts."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    scope: Optional[ClimateObservationScope] = None
    temperature_c: Optional[float] = Field(default=None, ge=-10.0, le=60.0)
    rainfall_mm: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    period_label: Optional[str] = Field(default=None, max_length=100)
    source: Optional[str] = Field(default=None, max_length=160)
    observation_date: Optional[date] = None

    @model_validator(mode="after")
    def validate_climate_values(self) -> "ClimateObservationInput":
        _ensure_finite(self.temperature_c, "temperature_c")
        _ensure_finite(self.rainfall_mm, "rainfall_mm")
        _ensure_finite(self.humidity_pct, "humidity_pct")
        if self.scope == ClimateObservationScope.UNSPECIFIED and any(
            v is not None for v in (self.temperature_c, self.rainfall_mm, self.humidity_pct)
        ):
            raise ValueError(
                "Climate observation scope cannot be UNSPECIFIED when numeric climate values are supplied."
            )
        return self


class ClimatePlanInput(BaseModel):
    """Scoped climate evidence containers; missing slots remain explicit rather than defaulted."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    current_weather: Optional[ClimateObservationInput] = None
    seasonal_climate_normal: Optional[ClimateObservationInput] = None
    crop_cycle_forecast: Optional[ClimateObservationInput] = None

    @model_validator(mode="after")
    def validate_window_scopes(self) -> "ClimatePlanInput":
        expected = [
            ("current_weather", self.current_weather, ClimateObservationScope.CURRENT_WEATHER),
            (
                "seasonal_climate_normal",
                self.seasonal_climate_normal,
                ClimateObservationScope.HISTORICAL_SEASONAL_NORMAL,
            ),
            (
                "crop_cycle_forecast",
                self.crop_cycle_forecast,
                ClimateObservationScope.CROP_CYCLE_FORECAST,
            ),
        ]
        for field_name, obs, req_scope in expected:
            if obs is not None and obs.scope is not None and obs.scope != req_scope:
                raise ValueError(
                    f"{field_name} requires climate scope '{req_scope.value}', got '{obs.scope.value}'."
                )
        return self


class WaterPlanInput(BaseModel):
    """Irrigation supply, volumetric water limit, effective rainfall, and soil moisture inputs."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    irrigation_available: Optional[bool] = None
    water_source: Optional[str] = Field(default=None, max_length=80)
    water_budget_enforced: bool = False
    available_water: Optional[float] = Field(default=None, ge=0.0)
    water_unit: Optional[str] = Field(default=None, min_length=1, max_length=32)
    water_area_scope: ObservationAreaScope = ObservationAreaScope.UNSPECIFIED
    effective_rainfall_mm: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    soil_moisture_contribution_mm: Optional[float] = Field(default=None, ge=0.0, le=5000.0)
    source: Optional[str] = Field(default=None, max_length=160)
    observation_date: Optional[date] = None

    @model_validator(mode="after")
    def validate_water_unit_and_scope(self) -> "WaterPlanInput":
        _ensure_finite(self.available_water, "available_water")
        _ensure_finite(self.effective_rainfall_mm, "effective_rainfall_mm")
        _ensure_finite(self.soil_moisture_contribution_mm, "soil_moisture_contribution_mm")

        if self.available_water is not None:
            if not self.water_unit:
                raise ValueError(
                    "water_unit is required when available_water is provided (e.g. 'm3', 'm3/ha', 'mm')."
                )
            try:
                w_mode, _, _ = resolve_water_supply_observation(self.available_water, self.water_unit)
            except UnitConversionError as exc:
                raise ValueError(str(exc)) from exc

            if w_mode == "per_ha":
                if self.water_area_scope not in (
                    ObservationAreaScope.PER_TOTAL_FARM_HA,
                    ObservationAreaScope.PER_CULTIVATED_HA,
                ):
                    raise ValueError(
                        f"Per-hectare water unit '{self.water_unit}' requires explicit water_area_scope "
                        "('per_total_farm_ha' or 'per_cultivated_ha')."
                    )
            elif self.water_area_scope in (
                ObservationAreaScope.PER_TOTAL_FARM_HA,
                ObservationAreaScope.PER_CULTIVATED_HA,
            ):
                raise ValueError(
                    f"Farm-total water unit '{self.water_unit}' conflicts with per-hectare water_area_scope "
                    f"'{self.water_area_scope.value}'."
                )
        elif self.water_unit is not None:
            try:
                resolve_water_supply_observation(0.0, self.water_unit)
            except UnitConversionError as exc:
                raise ValueError(str(exc)) from exc

        return self


class BudgetPlanInput(BaseModel):
    """Optional working-capital budget constraint with explicit area denominator semantics."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    enforced: bool = False
    available_budget: Optional[float] = Field(default=None, ge=0.0)
    budget_unit: str = Field(default="INR", min_length=1, max_length=24)
    budget_area_scope: ObservationAreaScope = ObservationAreaScope.UNSPECIFIED
    source: Optional[str] = Field(default=None, max_length=160)
    observation_date: Optional[date] = None

    @model_validator(mode="after")
    def validate_budget_unit_and_scope(self) -> "BudgetPlanInput":
        _ensure_finite(self.available_budget, "available_budget")
        b_mode, _ = _normalize_budget_unit_kind(self.budget_unit)

        if self.available_budget is not None:
            if b_mode == "per_ha":
                if self.budget_area_scope not in (
                    ObservationAreaScope.PER_TOTAL_FARM_HA,
                    ObservationAreaScope.PER_CULTIVATED_HA,
                ):
                    raise ValueError(
                        f"Per-hectare budget unit '{self.budget_unit}' requires explicit budget_area_scope "
                        "('per_total_farm_ha' or 'per_cultivated_ha')."
                    )
            elif self.budget_area_scope in (
                ObservationAreaScope.PER_TOTAL_FARM_HA,
                ObservationAreaScope.PER_CULTIVATED_HA,
            ):
                raise ValueError(
                    f"Total-farm budget unit '{self.budget_unit}' conflicts with per-hectare budget_area_scope "
                    f"'{self.budget_area_scope.value}'."
                )
        return self


class CropAreaBoundInput(BaseModel):
    """Per-crop area constraint in caller units, converted strictly to hectares."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    min_area: Optional[float] = Field(default=None, ge=0.0)
    max_area: Optional[float] = Field(default=None, gt=0.0)
    area_unit: str = Field(default="ha", min_length=1, max_length=24)
    must_plant: bool = False
    source: Optional[str] = Field(default=None, max_length=160)

    def normalized_min_ha(self) -> Optional[float]:
        if self.min_area is None:
            return None
        if self.min_area == 0.0:
            area_to_hectares(1.0, self.area_unit)
            return 0.0
        return area_to_hectares(self.min_area, self.area_unit)

    def normalized_max_ha(self) -> Optional[float]:
        if self.max_area is None:
            return None
        return area_to_hectares(self.max_area, self.area_unit)

    @model_validator(mode="after")
    def validate_bounds(self) -> "CropAreaBoundInput":
        _ensure_finite(self.min_area, "min_area")
        _ensure_finite(self.max_area, "max_area")
        try:
            area_to_hectares(1.0, self.area_unit)
            min_ha = self.normalized_min_ha()
            max_ha = self.normalized_max_ha()
        except UnitConversionError as exc:
            raise ValueError(str(exc)) from exc

        if min_ha is not None and max_ha is not None and min_ha > max_ha:
            raise ValueError(
                f"min_area ({min_ha:.6f} ha) cannot exceed max_area ({max_ha:.6f} ha)."
            )
        return self


class FarmerCostItemPlanInput(BaseModel):
    """Caller-supplied cost, or an explicit farmer attestation that it does not apply."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    category: str = Field(..., min_length=1, max_length=60)
    amount: Optional[float] = Field(default=None, ge=0.0, le=100000000.0)
    unit: str = Field(default="INR/acre", min_length=1, max_length=24)
    notes: Optional[str] = Field(default=None, max_length=120)
    not_applicable: bool = False
    applicable: Optional[bool] = None

    def canonical_downstream_unit(self) -> str:
        return canonicalize_cost_unit(self.unit)

    @model_validator(mode="after")
    def validate_cost_unit_and_category(self) -> "FarmerCostItemPlanInput":
        if self.amount is not None:
            _ensure_finite(self.amount, "amount")
        if normalize_cost_category(self.category) is None:
            raise ValueError(
                f"Unknown cultivation cost category '{self.category}'. "
                f"Supported categories: {', '.join(COST_CATEGORIES)}."
            )
        if self.not_applicable and self.applicable is True:
            raise ValueError("not_applicable=true conflicts with applicable=true")
        is_not_applicable = self.not_applicable or self.applicable is False
        if is_not_applicable and self.amount is not None:
            raise ValueError("A not-applicable farmer cost must omit amount")
        if self.amount is None and not is_not_applicable:
            raise ValueError("An applicable farmer cost requires an amount")
        canon_unit = canonicalize_cost_unit(self.unit)
        if self.amount is not None:
            try:
                m1_unit = "INR" if canon_unit == "TOTAL_INR" else canon_unit
                cost_to_inr_per_ha(self.amount, m1_unit, area_ha=1.0)
            except UnitConversionError as exc:
                raise ValueError(str(exc)) from exc
        return self


def _validate_farmer_cost_crop_keys(
    farmer_costs_by_crop: Optional[Dict[str, List[FarmerCostItemPlanInput]]],
) -> None:
    """Ensure farmer costs target supported crop profiles and reject canonical aliases twice."""
    if not farmer_costs_by_crop:
        return

    seen_cost_ids: Dict[str, str] = {}
    for crop_key in farmer_costs_by_crop:
        profile = agricultural_data_service.get_crop_profile(crop_key)
        if profile is None:
            supported = ", ".join(
                p.crop_id for p in agricultural_data_service.list_supported_crops()
            )
            raise ValueError(
                f"Unsupported crop '{crop_key}' in farmer_costs_by_crop. "
                f"Supported crops: {supported}."
            )
        if profile.crop_id in seen_cost_ids:
            raise ValueError(
                f"Duplicate canonical crop entry in farmer_costs_by_crop: '{crop_key}' and "
                f"'{seen_cost_ids[profile.crop_id]}' both resolve to '{profile.crop_id}'."
            )
        seen_cost_ids[profile.crop_id] = crop_key


class FarmerPriceOverridePlanInput(BaseModel):
    """Caller-supplied crop market price override validated against canonical price units."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    price: float = Field(..., gt=0.0, le=10000000.0)
    unit: str = Field(default="quintal", min_length=1, max_length=24)

    def canonical_downstream_unit(self) -> str:
        return canonicalize_price_override_unit(self.unit)

    @model_validator(mode="after")
    def validate_price_unit(self) -> "FarmerPriceOverridePlanInput":
        _ensure_finite(self.price, "price")
        canon_unit = canonicalize_price_override_unit(self.unit)
        try:
            price_to_inr_per_tonne(self.price, canon_unit)
        except UnitConversionError as exc:
            raise ValueError(str(exc)) from exc
        return self


class DecisionPreferencesInput(BaseModel):
    """Farmer risk, market, evidence, and sensitivity preferences for M3/M4 engines."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    risk_preference: RiskPreferenceLevel = RiskPreferenceLevel.BALANCED
    max_acceptable_loss_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    mcda_weights: Optional[MCDAWeightConfig] = None
    allow_scale_of_finance_estimates: bool = False
    allow_validated_forecast: bool = False
    include_conditional_crops: bool = False
    preferred_market: Optional[str] = Field(default=None, min_length=1, max_length=100)
    mandi_distance_km: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    marketable_yield_pct: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    additional_selling_cost_inr: float = Field(default=0.0, ge=0.0, le=10000000.0)
    run_sensitivity: bool = True
    source: Optional[str] = Field(default=None, max_length=160)


class DecisionPlanRequest(BaseModel):
    """Strict validated request contract for integrated Agry-Key decision planning."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    state: str = Field(default="Kerala", min_length=1, max_length=80)
    district: str = Field(default="Palakkad", min_length=1, max_length=80)
    taluk: Optional[str] = Field(default=None, min_length=1, max_length=80)
    geo_id: Optional[str] = Field(default=None, max_length=64)
    geo_type: Optional[str] = Field(default=None, max_length=32)
    village: Optional[str] = Field(default=None, max_length=80)
    panchayat: Optional[str] = Field(default=None, max_length=120)
    block: Optional[str] = Field(default=None, max_length=120)
    geo_resolution_status: Optional[str] = Field(default=None, max_length=32)
    geo_match_method: Optional[str] = Field(default=None, max_length=40)
    season: Optional[str] = Field(default=None, min_length=1, max_length=40)
    planting_month: Optional[int] = Field(default=None, ge=1, le=12)
    max_duration_days: Optional[int] = Field(default=None, gt=0, le=1825)

    farm_area: float = Field(..., gt=0.0, le=25000.0)
    area_unit: str = Field(default="ha", min_length=1, max_length=24)
    irrigable_area: Optional[float] = Field(default=None, ge=0.0, le=25000.0)
    irrigable_area_unit: Optional[str] = Field(default=None, min_length=1, max_length=24)
    farmer_min_viable_area: Optional[float] = Field(default=None, gt=0.0, le=25000.0)
    farmer_min_viable_area_unit: Optional[str] = Field(default=None, min_length=1, max_length=24)

    crops: Optional[List[str]] = None
    soil_info: Optional[SoilObservationInput] = None
    climate: Optional[ClimatePlanInput] = None
    water: WaterPlanInput = Field(default_factory=WaterPlanInput)
    budget: Optional[BudgetPlanInput] = None
    crop_bounds: Optional[Dict[str, CropAreaBoundInput]] = None
    farmer_costs_by_crop: Optional[Dict[str, List[FarmerCostItemPlanInput]]] = None
    farmer_prices_by_crop: Optional[Dict[str, FarmerPriceOverridePlanInput]] = None
    preferences: DecisionPreferencesInput = Field(default_factory=DecisionPreferencesInput)
    observation_date: Optional[date] = None

    def normalized_farm_area_ha(self) -> float:
        return area_to_hectares(self.farm_area, self.area_unit)

    @model_validator(mode="after")
    def validate_request_semantics(self) -> "DecisionPlanRequest":
        _ensure_finite(self.farm_area, "farm_area")
        _ensure_finite(self.irrigable_area, "irrigable_area")
        _ensure_finite(self.farmer_min_viable_area, "farmer_min_viable_area")

        try:
            farm_ha = area_to_hectares(self.farm_area, self.area_unit)
        except UnitConversionError as exc:
            raise ValueError(str(exc)) from exc
        if farm_ha > 10000.0:
            raise ValueError("Converted farm_area cannot exceed 10,000 hectares.")

        if self.irrigable_area is not None:
            irr_unit = self.irrigable_area_unit or self.area_unit
            try:
                if self.irrigable_area == 0.0:
                    area_to_hectares(1.0, irr_unit)
                    irr_ha = 0.0
                else:
                    irr_ha = area_to_hectares(self.irrigable_area, irr_unit)
            except UnitConversionError as exc:
                raise ValueError(f"Invalid irrigable_area unit '{irr_unit}': {exc}") from exc
            if irr_ha > farm_ha + 1e-6:
                raise ValueError(
                    f"irrigable_area ({irr_ha:.6f} ha) cannot exceed farm_area ({farm_ha:.6f} ha)."
                )

        if self.farmer_min_viable_area is not None:
            min_unit = self.farmer_min_viable_area_unit or self.area_unit
            try:
                min_viable_ha = area_to_hectares(self.farmer_min_viable_area, min_unit)
            except UnitConversionError as exc:
                raise ValueError(f"Invalid farmer_min_viable_area unit '{min_unit}': {exc}") from exc
            if min_viable_ha > farm_ha + 1e-6:
                raise ValueError(
                    f"farmer_min_viable_area ({min_viable_ha:.6f} ha) exceeds farm_area ({farm_ha:.6f} ha)."
                )

        selected_crop_ids: Optional[List[str]] = None
        if self.crops is not None:
            if len(self.crops) == 0:
                raise ValueError(
                    "crops cannot be an empty list; omit crops to evaluate all supported crops or provide valid crop identifiers."
                )
            seen: set[str] = set()
            selected_crop_ids = []
            for raw_crop in self.crops:
                cid = _normalize_crop_identifier(raw_crop)
                if cid not in seen:
                    seen.add(cid)
                    selected_crop_ids.append(cid)

        if self.crop_bounds:
            seen_bound_ids: Dict[str, str] = {}
            total_forced_min = 0.0
            for crop_key, bound in self.crop_bounds.items():
                cid = _normalize_crop_identifier(crop_key)
                if cid in seen_bound_ids:
                    raise ValueError(
                        f"Duplicate canonical crop entry in crop_bounds: '{crop_key}' and "
                        f"'{seen_bound_ids[cid]}' both resolve to '{cid}'."
                    )
                seen_bound_ids[cid] = crop_key
                if selected_crop_ids is not None and cid not in selected_crop_ids:
                    raise ValueError(
                        f"crop_bounds specifies '{crop_key}', which is not in the requested crops list."
                    )
                b_min_ha = bound.normalized_min_ha()
                if b_min_ha is not None:
                    if b_min_ha > farm_ha + 1e-6:
                        raise ValueError(
                            f"crop_bounds[{crop_key!r}].min_area ({b_min_ha:.6f} ha) exceeds total farm_area ({farm_ha:.6f} ha)."
                        )
                    if bound.must_plant:
                        total_forced_min += b_min_ha
            if total_forced_min > farm_ha + 1e-6:
                raise ValueError(
                    f"Combined must_plant minimum areas ({total_forced_min:.6f} ha) exceed farm_area ({farm_ha:.6f} ha)."
                )

        _validate_farmer_cost_crop_keys(self.farmer_costs_by_crop)

        if self.farmer_prices_by_crop:
            seen_price_ids: Dict[str, str] = {}
            for crop_key in self.farmer_prices_by_crop:
                cid = _normalize_crop_identifier(crop_key)
                if cid in seen_price_ids:
                    raise ValueError(
                        f"Duplicate canonical crop entry in farmer_prices_by_crop: '{crop_key}' and "
                        f"'{seen_price_ids[cid]}' both resolve to '{cid}'."
                    )
                seen_price_ids[cid] = crop_key

        return self


class FarmContextSummary(BaseModel):
    """Normalized farm context summary emitted with decision planning responses."""

    model_config = ConfigDict(frozen=True)

    authorized_farmer_profile_id: Optional[int] = None
    state: str
    district: str
    taluk: Optional[str] = None
    geo_id: Optional[str] = None
    geo_type: Optional[str] = None
    village: Optional[str] = None
    panchayat: Optional[str] = None
    block: Optional[str] = None
    geo_resolution_status: Optional[str] = None
    geo_match_method: Optional[str] = None
    season: Optional[str] = None
    planting_month: Optional[int] = None
    max_duration_days: Optional[int] = None
    farm_area_ha: float = Field(gt=0.0)
    farm_area_unit: str = "ha"
    original_farm_area: float = Field(gt=0.0)
    original_area_unit: str
    evaluated_crops: List[str] = Field(default_factory=list)
    risk_preference: RiskPreferenceLevel
    allow_scale_of_finance_estimates: bool = False
    allow_validated_forecast: bool = False
    include_conditional_crops: bool = False
    water_scope: ObservationAreaScope
    budget_scope: ObservationAreaScope
    climate_scopes_provided: List[str] = Field(default_factory=list)


class DecisionPlanResponse(BaseModel):
    """Versioned orchestration response combining M3 MCDA ranking and M4 farm allocation."""

    model_config = ConfigDict(frozen=True)

    api_schema_version: str = DECISION_API_SCHEMA_VERSION
    ranking_engine_version: str
    allocation_engine_version: str
    plan_status: str

    farm_context: FarmContextSummary
    recommended_crop_id: Optional[str] = None
    ranking: CropRankingResponse
    allocation: FarmAllocationResponse

    input_provenance: Dict[str, ProvenanceObservation[Any]] = Field(default_factory=dict)
    missing_inputs: List[str] = Field(default_factory=list)
    warnings: List[str] = Field(default_factory=list)
    disclaimers: List[str] = Field(default_factory=list)
    crop_advice_availability: List[CropAdviceAvailability] = Field(default_factory=list)


class AutoDecisionRequest(BaseModel):
    """Location-driven automatic alternative crop recommendation request."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    village: Optional[str] = None
    sub_district: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    geo_type: Optional[str] = None
    location_source: str = "GPS"
    plot_id: Optional[int] = Field(default=None, gt=0)
    original_crop: Optional[str] = None
    season: Optional[str] = None
    farm_area: Optional[float] = Field(default=None, gt=0.0)
    area_unit: str = "acres"
    irrigation_available: Optional[bool] = None
    budget_inr: Optional[float] = Field(default=None, gt=0.0)
    risk_preference: RiskPreferenceLevel = RiskPreferenceLevel.BALANCED
    farmer_costs_by_crop: Optional[Dict[str, List[FarmerCostItemPlanInput]]] = None
    allow_remote_soil: bool = False

    @model_validator(mode="after")
    def validate_farmer_cost_inputs(self) -> "AutoDecisionRequest":
        _validate_farmer_cost_crop_keys(self.farmer_costs_by_crop)
        return self


class AutoAlternativeCropItem(BaseModel):
    """Profit-ranked alternative crop comparison card for mobile presentation."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    suitability_status: str
    forecast_verified: bool = False
    price_source_type: Optional[str] = None
    price_source: Optional[str] = None
    price_observation_date: Optional[str] = None
    price_target_date: Optional[str] = None
    price_is_stale: Optional[bool] = None
    price_lower_inr_per_tonne: Optional[float] = None
    price_upper_inr_per_tonne: Optional[float] = None
    yield_model_version: Optional[str] = None
    evidence_coverage_pct: Optional[float] = Field(default=None, ge=0, le=100)
    optimistic_return_inr: Optional[float] = None
    forecast_model: Optional[str] = None
    conservative_return_inr: Optional[float] = None
    expected_yield_t_ha: Optional[float] = None
    expected_price_inr_per_tonne: Optional[float] = None
    total_cultivation_cost_inr: Optional[float] = None
    expected_net_profit_inr: Optional[float] = None
    included_transport_inr: Optional[float] = None
    price_market: Optional[str] = None
    price_commodity: Optional[str] = None
    price_variety: Optional[str] = None
    cost_basis: Optional[str] = None
    cost_sources: dict[str, str] = Field(default_factory=dict)
    cost_items_inr: dict[str, Optional[float]] = Field(default_factory=dict)
    additional_selling_expenses_inr: Optional[float] = None
    market_distance_km: Optional[float] = None
    market_distance_source: Optional[str] = None
    profit_difference_vs_original_inr: Optional[float] = None
    investment_requirement_inr: Optional[float] = None
    crop_duration_days: Optional[int] = None
    market_availability: str
    main_risks: List[str] = Field(default_factory=list)
    confidence_level: str
    data_quality: str
    explanation: str


class SeasonalCropIdea(BaseModel):
    """Season-window candidate kept separate from financially verified alternatives."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    suitability_status: Literal["SEASONAL_CANDIDATE", "CONDITIONAL"]
    unverified_inputs: List[str] = Field(default_factory=list)
    profit_estimate_status: Literal["NOT_ESTIMATED"] = "NOT_ESTIMATED"


class CropFinancialGateResult(BaseModel):
    """Per-crop financial gate summary, with blockers but no unverified returns."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    status: Literal[
        "NOT_EVALUATED",
        "BLOCKED",
        "BUDGET_CONSTRAINED",
        "FINANCIAL_CHECKS_PASSED",
    ]
    conditional_field_option: bool = False
    blocking_evidence: List[str] = Field(default_factory=list)
    explanation: List[str] = Field(default_factory=list)


class AutoDecisionResponse(BaseModel):
    """Location-aware automatic recommendation response preserving M1-M6 determinism."""

    model_config = ConfigDict(frozen=True)

    location_context: Dict[str, Any]
    geo_resolution_status: str = "UNRESOLVED"
    geo_candidates: List[Dict[str, Any]] = Field(default_factory=list)
    data_collection_status: Dict[str, Any]
    recommendation_status: Literal[
        "VALIDATED_FINANCIAL",
        "BUDGET_CONSTRAINED",
        "CROP_IDEAS_ONLY",
        "NO_SEASONAL_CANDIDATE",
        "LOCATION_REQUIRED",
        "INSUFFICIENT_AGRONOMIC_EVIDENCE",
    ] = "INSUFFICIENT_AGRONOMIC_EVIDENCE"
    comparison_risk_preference: Optional[RiskPreferenceLevel] = None
    seasonal_crop_ideas: List[SeasonalCropIdea] = Field(default_factory=list)
    crop_financial_gate_results: List[CropFinancialGateResult] = Field(default_factory=list)
    original_crop_id: Optional[str] = None
    original_crop_net_profit_inr: Optional[float] = None
    active_plot_id: Optional[int] = None
    active_plot_name: Optional[str] = None
    active_plot_crop_sowed: Optional[bool] = None
    active_plot_current_crop: Optional[str] = None
    recommended_alternatives: List[AutoAlternativeCropItem] = Field(default_factory=list)
    decision_plan: Optional[DecisionPlanResponse] = None
    stale_warnings: List[str] = Field(default_factory=list)
    last_updated_at: Optional[str] = None
    crop_advice_availability: List[CropAdviceAvailability] = Field(default_factory=list)
