"""Application orchestration service for Agry-Key Phase 2 Decision Planning.

Bridges versioned REST DTOs (`app.schemas.decision`) to Milestone 1-4 domain
engines (`MCDACropRankingEngine` and `FarmAllocationEngine`) cleanly:
- Converts caller units strictly via M1 helpers (`units.py`)
- Preserves explicit `ProvenanceObservation` metadata and `ObservationAreaScope`
- Never coerces missing rainfall/water/budget/soil/price/cost inputs to zero
- Executes MCDA ranking first and passes `ranking_response` directly to allocation
- Enforces server-resolved `authorized_farmer_profile_id` ownership semantics
"""

from datetime import date, datetime
import logging
import math
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality
from app.intelligence.decision.allocation import FarmAllocationEngine, farm_allocation_engine
from app.intelligence.decision.allocation_models import CropAreaBound, FarmAllocationResponse
from app.intelligence.decision.models import (
    BudgetConstraint,
    ClimateObservationScope,
    ClimateWindowInput,
    FarmerRiskPreference,
    FarmProfileSpec,
    LandAvailability,
    MissingDataStatus,
    ObservationAreaScope,
    ProvenanceObservation,
    WaterAvailability,
    missing_observation,
)
from app.intelligence.decision.ranking import MCDACropRankingEngine, mcda_crop_ranking_engine
from app.intelligence.decision.ranking_models import CropRankingResponse
from app.intelligence.decision.units import (
    CanonicalUnit,
    area_to_hectares,
    millimetres_to_m3_per_ha,
    resolve_water_supply_observation,
)
from app.models.soil import FarmerSoilHealthCard
from app.schemas.decision import (
    ClimateObservationInput,
    DecisionPlanRequest,
    DecisionPlanResponse,
    FarmContextSummary,
    SoilObservationInput,
    WaterPlanInput,
)
from app.services.agricultural_data_service import AgriculturalDataService, agricultural_data_service

logger = logging.getLogger(__name__)

PRICE_ONLY_CROP_IDS = frozenset({"cotton", "maize", "pulses", "wheat"})


def _dedupe_preserve_order(items: List[str]) -> List[str]:
    seen: set[str] = set()
    out: List[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _convert_climate_window(
    obs: Optional[ClimateObservationInput],
    default_scope: ClimateObservationScope,
) -> Optional[ClimateWindowInput]:
    if obs is None:
        return None
    if (
        obs.temperature_c is None
        and obs.rainfall_mm is None
        and obs.humidity_pct is None
        and obs.period_label is None
        and obs.source is None
        and obs.observation_date is None
    ):
        return None
    return ClimateWindowInput(
        scope=obs.scope or default_scope,
        temperature_c=obs.temperature_c,
        rainfall_mm=obs.rainfall_mm,
        humidity_pct=obs.humidity_pct,
        period_label=obs.period_label,
        source=obs.source or "Caller / API Request",
        observation_date=obs.observation_date,
    )


class DecisionOrchestrationService:
    """Thin, deterministic orchestration layer around M1-M4 decision engines."""

    def __init__(
        self,
        *,
        ranking_engine: Optional[MCDACropRankingEngine] = None,
        allocation_engine: Optional[FarmAllocationEngine] = None,
        data_service: Optional[AgriculturalDataService] = None,
    ):
        self.ranking_engine = ranking_engine or mcda_crop_ranking_engine
        self.allocation_engine = allocation_engine or farm_allocation_engine
        self.data_service = data_service or agricultural_data_service

    def _resolve_target_crops(self, requested_crops: Optional[List[str]]) -> List[str]:
        if requested_crops is None:
            return [p.crop_name for p in self.data_service.list_supported_crops()]
        resolved: List[str] = []
        seen_ids: set[str] = set()
        for raw_crop in requested_crops:
            profile = self.data_service.get_crop_profile(raw_crop)
            if profile is None:
                crop_id = raw_crop.strip().lower().replace(" ", "_")
                if crop_id in PRICE_ONLY_CROP_IDS:
                    if crop_id not in seen_ids:
                        seen_ids.add(crop_id)
                        resolved.append(crop_id)
                    continue
                supported = ", ".join(p.crop_id for p in self.data_service.list_supported_crops())
                raise ValueError(f"Unsupported crop '{raw_crop}'. Supported crops: {supported}.")
            if profile.crop_id not in seen_ids:
                seen_ids.add(profile.crop_id)
                resolved.append(profile.crop_name)
        return resolved

    def _build_land_availability(
        self,
        request: DecisionPlanRequest,
        *,
        region: str,
        persisted_provenance: Optional[Dict[str, ProvenanceObservation[Any]]] = None,
    ) -> LandAvailability:
        farm_area_ha = area_to_hectares(request.farm_area, request.area_unit)
        persisted_land = (persisted_provenance or {}).get("total_available_ha")
        total_land_obs = ProvenanceObservation[float](
            value=farm_area_ha,
            unit=CanonicalUnit.HECTARE.value,
            source=persisted_land.source if persisted_land is not None else "Caller / API Request",
            region=region,
            applicable_season=request.season,
            observation_date=(
                persisted_land.observation_date
                if persisted_land is not None and persisted_land.observation_date is not None
                else request.observation_date
            ),
            data_quality=(
                persisted_land.data_quality
                if persisted_land is not None
                else DataQuality.FARMER_PROVIDED
            ),
            missing_status=MissingDataStatus.AVAILABLE,
            original_value=request.farm_area,
            original_unit=request.area_unit,
            conversion_method=(
                persisted_land.conversion_method
                if persisted_land is not None and persisted_land.conversion_method
                else "area_to_hectares"
            ),
            notes=persisted_land.notes if persisted_land is not None else None,
        )

        irrigable_obs: Optional[ProvenanceObservation[float]] = None
        if request.irrigable_area is not None:
            irr_unit = request.irrigable_area_unit or request.area_unit
            irr_ha = 0.0 if request.irrigable_area == 0.0 else area_to_hectares(request.irrigable_area, irr_unit)
            irrigable_obs = ProvenanceObservation[float](
                value=irr_ha,
                unit=CanonicalUnit.HECTARE.value,
                source="Caller / API Request",
                region=region,
                applicable_season=request.season,
                observation_date=request.observation_date,
                data_quality=DataQuality.FARMER_PROVIDED,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=request.irrigable_area,
                original_unit=irr_unit,
                conversion_method="area_to_hectares",
            )

        min_viable_ha: Optional[float] = None
        if request.farmer_min_viable_area is not None:
            min_unit = request.farmer_min_viable_area_unit or request.area_unit
            min_viable_ha = area_to_hectares(request.farmer_min_viable_area, min_unit)

        return LandAvailability(
            total_available_ha=total_land_obs,
            irrigable_ha=irrigable_obs,
            farmer_min_viable_area_ha=min_viable_ha,
        )

    def _build_water_availability(
        self,
        request: DecisionPlanRequest,
        *,
        region: str,
    ) -> WaterAvailability:
        w = request.water
        source_label = w.source or "Caller / API Request"
        obs_date = w.observation_date or request.observation_date

        if w.irrigation_available is None:
            irrigation_obs: ProvenanceObservation[bool] = missing_observation(
                unit="boolean",
                missing_status=MissingDataStatus.NOT_PROVIDED,
                source=source_label if w.source else None,
                region=region,
                applicable_season=request.season,
                notes="Irrigation availability not provided by caller.",
            )
        else:
            irrigation_obs = ProvenanceObservation[bool](
                value=w.irrigation_available,
                unit="boolean",
                source=source_label,
                region=region,
                applicable_season=request.season,
                observation_date=obs_date,
                data_quality=DataQuality.FARMER_PROVIDED,
                missing_status=MissingDataStatus.AVAILABLE,
            )

        resolved_scope = w.water_area_scope
        if w.available_water is not None:
            if not w.water_unit:
                raise ValueError("water_unit is required when available_water is supplied.")
            w_mode, w_norm_val, _ = resolve_water_supply_observation(w.available_water, w.water_unit)
            if w_mode == "total":
                resolved_scope = ObservationAreaScope.TOTAL_FARM
                water_vol_obs = ProvenanceObservation[float](
                    value=w_norm_val,
                    unit=CanonicalUnit.CUBIC_METRE.value,
                    source=source_label,
                    region=region,
                    applicable_season=request.season,
                    observation_date=obs_date,
                    data_quality=DataQuality.FARMER_PROVIDED,
                    missing_status=MissingDataStatus.AVAILABLE,
                    original_value=w.available_water,
                    original_unit=w.water_unit,
                    conversion_method="resolve_water_supply_observation",
                )
            else:
                if resolved_scope not in (
                    ObservationAreaScope.PER_TOTAL_FARM_HA,
                    ObservationAreaScope.PER_CULTIVATED_HA,
                ):
                    raise ValueError(
                        f"Per-hectare water unit '{w.water_unit}' requires explicit water_area_scope."
                    )
                water_vol_obs = ProvenanceObservation[float](
                    value=w_norm_val,
                    unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                    source=source_label,
                    region=region,
                    applicable_season=request.season,
                    observation_date=obs_date,
                    data_quality=DataQuality.FARMER_PROVIDED,
                    missing_status=MissingDataStatus.AVAILABLE,
                    original_value=w.available_water,
                    original_unit=w.water_unit,
                    conversion_method="resolve_water_supply_observation",
                    notes=f"Per-hectare irrigation water observation (scope={resolved_scope.value}).",
                )
        else:
            missing_water_unit = CanonicalUnit.CUBIC_METRE
            if w.water_unit:
                _, _, canon_missing_u = resolve_water_supply_observation(0.0, w.water_unit)
                if canon_missing_u == CanonicalUnit.CUBIC_METRE_PER_HA.value:
                    missing_water_unit = CanonicalUnit.CUBIC_METRE_PER_HA
            elif resolved_scope in (
                ObservationAreaScope.PER_TOTAL_FARM_HA,
                ObservationAreaScope.PER_CULTIVATED_HA,
            ):
                missing_water_unit = CanonicalUnit.CUBIC_METRE_PER_HA
            water_vol_obs = missing_observation(
                unit=missing_water_unit,
                missing_status=MissingDataStatus.NOT_PROVIDED,
                source=source_label if w.source else None,
                region=region,
                applicable_season=request.season,
                notes="Available irrigation water volume/depth not provided by caller.",
            )

        if w.effective_rainfall_mm is not None:
            eff_rain_m3_ha = millimetres_to_m3_per_ha(w.effective_rainfall_mm)
            eff_rain_obs = ProvenanceObservation[float](
                value=eff_rain_m3_ha,
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                source=source_label,
                region=region,
                applicable_season=request.season,
                observation_date=obs_date,
                data_quality=DataQuality.FARMER_PROVIDED,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=w.effective_rainfall_mm,
                original_unit="mm",
                conversion_method="millimetres_to_m3_per_ha (1 mm * 1 ha = 10 m3)",
            )
        else:
            eff_rain_obs = missing_observation(
                unit=CanonicalUnit.CUBIC_METRE_PER_HA,
                missing_status=MissingDataStatus.NOT_PROVIDED,
                source=source_label if w.source else None,
                region=region,
                applicable_season=request.season,
                notes="Effective crop-cycle rainfall contribution not provided.",
            )

        if w.soil_moisture_contribution_mm is not None:
            sm_m3_ha = millimetres_to_m3_per_ha(w.soil_moisture_contribution_mm)
            soil_moisture_obs = ProvenanceObservation[float](
                value=sm_m3_ha,
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                source=source_label,
                region=region,
                applicable_season=request.season,
                observation_date=obs_date,
                data_quality=DataQuality.FARMER_PROVIDED,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=w.soil_moisture_contribution_mm,
                original_unit="mm",
                conversion_method="millimetres_to_m3_per_ha (1 mm * 1 ha = 10 m3)",
            )
        else:
            soil_moisture_obs = missing_observation(
                unit=CanonicalUnit.CUBIC_METRE_PER_HA,
                missing_status=MissingDataStatus.NOT_PROVIDED,
                source=source_label if w.source else None,
                region=region,
                applicable_season=request.season,
                notes="Initial soil moisture contribution not provided.",
            )

        return WaterAvailability(
            irrigation_available=irrigation_obs,
            water_source=w.water_source,
            water_budget_enforced=w.water_budget_enforced,
            water_area_scope=resolved_scope,
            available_water_m3=water_vol_obs,
            effective_rainfall_m3_per_ha=eff_rain_obs,
            soil_moisture_contribution_m3_per_ha=soil_moisture_obs,
        )

    def _build_budget_constraint(
        self,
        request: DecisionPlanRequest,
        *,
        region: str,
    ) -> Optional[BudgetConstraint]:
        b = request.budget
        if b is None:
            return None

        source_label = b.source or "Caller / API Request"
        obs_date = b.observation_date or request.observation_date
        b_unit_norm = (b.budget_unit or "INR").strip().lower().replace("₹", "inr").replace("rs", "inr")
        is_per_ha = b_unit_norm in ("inr/ha", "inr/hectare")
        resolved_scope = b.budget_area_scope

        if b.available_budget is not None:
            val = round(float(b.available_budget), 2)
            if is_per_ha:
                if resolved_scope not in (
                    ObservationAreaScope.PER_TOTAL_FARM_HA,
                    ObservationAreaScope.PER_CULTIVATED_HA,
                ):
                    raise ValueError(
                        f"Per-hectare budget unit '{b.budget_unit}' requires explicit budget_area_scope."
                    )
                canon_unit = CanonicalUnit.INR_PER_HA.value
            else:
                resolved_scope = ObservationAreaScope.TOTAL_FARM
                canon_unit = CanonicalUnit.INR.value

            budget_obs = ProvenanceObservation[float](
                value=val,
                unit=canon_unit,
                source=source_label,
                region=region,
                applicable_season=request.season,
                observation_date=obs_date,
                data_quality=DataQuality.FARMER_PROVIDED,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=b.available_budget,
                original_unit=b.budget_unit,
                conversion_method="direct_canonical_inr",
                notes=(
                    f"Per-hectare working-capital budget (scope={resolved_scope.value})."
                    if is_per_ha
                    else "Total-farm working-capital budget limit (INR)."
                ),
            )
        else:
            budget_obs = missing_observation(
                unit=CanonicalUnit.INR_PER_HA if is_per_ha else CanonicalUnit.INR,
                missing_status=MissingDataStatus.NOT_PROVIDED,
                source=source_label if b.source else None,
                region=region,
                applicable_season=request.season,
                notes="Working-capital budget amount not provided by caller.",
            )

        return BudgetConstraint(
            enforced=b.enforced,
            budget_area_scope=resolved_scope,
            available_budget_inr=budget_obs,
        )

    def _build_farm_profile_spec(
        self,
        request: DecisionPlanRequest,
        *,
        authorized_farmer_profile_id: Optional[int],
        persisted_provenance: Optional[Dict[str, ProvenanceObservation[Any]]] = None,
    ) -> FarmProfileSpec:
        region = f"{request.state}/{request.district}"
        land = self._build_land_availability(
            request,
            region=region,
            persisted_provenance=persisted_provenance,
        )
        water = self._build_water_availability(request, region=region)
        budget = self._build_budget_constraint(request, region=region)

        soil = request.soil_info
        climate = request.climate
        current_w = (
            _convert_climate_window(climate.current_weather, ClimateObservationScope.CURRENT_WEATHER)
            if climate is not None
            else None
        )
        seasonal_w = (
            _convert_climate_window(
                climate.seasonal_climate_normal,
                ClimateObservationScope.HISTORICAL_SEASONAL_NORMAL,
            )
            if climate is not None
            else None
        )
        forecast_w = (
            _convert_climate_window(
                climate.crop_cycle_forecast,
                ClimateObservationScope.CROP_CYCLE_FORECAST,
            )
            if climate is not None
            else None
        )

        return FarmProfileSpec(
            farmer_profile_id=authorized_farmer_profile_id,
            state=request.state,
            district=request.district,
            taluk=request.taluk,
            season=request.season,
            planting_month=request.planting_month,
            max_duration_days=request.max_duration_days,
            land=land,
            water=water,
            budget=budget,
            risk_preference=FarmerRiskPreference(
                preference=request.preferences.risk_preference,
                max_acceptable_loss_pct=request.preferences.max_acceptable_loss_pct,
            ),
            soil_type=soil.soil_type if soil else None,
            soil_ph=soil.soil_ph if soil else None,
            nitrogen_kg_ha=soil.nitrogen_kg_ha if soil else None,
            phosphorus_kg_ha=soil.phosphorus_kg_ha if soil else None,
            potassium_kg_ha=soil.potassium_kg_ha if soil else None,
            organic_carbon_pct=soil.organic_carbon_pct if soil else None,
            drainage=soil.drainage if soil else None,
            current_weather=current_w,
            seasonal_climate_normal=seasonal_w,
            crop_cycle_forecast=forecast_w,
            use_regional_soil_estimate=soil.use_regional_soil_estimate if soil else False,
            soil_data_quality=soil.data_quality if soil else None,
            soil_source=soil.source if soil else None,
            soil_evidence_type=soil.evidence_type if soil else None,
            soil_observation_date=soil.observation_date.isoformat() if soil and soil.observation_date else None,
            soil_retrieved_at=soil.retrieved_at if soil else None,
            soil_geographic_scope=soil.geographic_scope if soil else None,
            soil_confidence=soil.confidence if soil else None,
            soil_limitations=soil.limitations if soil else None,
        )

    def _normalize_crop_inputs(
        self,
        request: DecisionPlanRequest,
    ) -> tuple[
        Dict[str, CropAreaBound],
        Dict[str, List[Dict[str, Any]]],
        Dict[str, Dict[str, Any]],
    ]:
        crop_bounds: Dict[str, CropAreaBound] = {}
        if request.crop_bounds:
            for raw_crop, bnd in request.crop_bounds.items():
                profile = self.data_service.get_crop_profile(raw_crop)
                if profile is None:
                    raise ValueError(f"Unsupported crop '{raw_crop}' in crop_bounds.")
                if profile.crop_id in crop_bounds:
                    raise ValueError(
                        f"Duplicate canonical crop entry '{raw_crop}' in crop_bounds (resolves to '{profile.crop_id}')."
                    )
                crop_bounds[profile.crop_id] = CropAreaBound(
                    min_area_ha=bnd.normalized_min_ha(),
                    max_area_ha=bnd.normalized_max_ha(),
                    must_plant=bnd.must_plant,
                    source=bnd.source or "Caller / API Request",
                )

        farmer_costs: Dict[str, List[Dict[str, Any]]] = {}
        if request.farmer_costs_by_crop:
            for raw_crop, items in request.farmer_costs_by_crop.items():
                profile = self.data_service.get_crop_profile(raw_crop)
                if profile is None:
                    raise ValueError(f"Unsupported crop '{raw_crop}' in farmer_costs_by_crop.")
                if profile.crop_name in farmer_costs:
                    raise ValueError(
                        f"Duplicate canonical crop entry '{raw_crop}' in farmer_costs_by_crop (resolves to '{profile.crop_id}')."
                    )
                farmer_costs[profile.crop_name] = [
                    {
                        "category": item.category,
                        "amount": item.amount,
                        "unit": item.canonical_downstream_unit(),
                        "notes": item.notes,
                        "not_applicable": item.not_applicable,
                        "applicable": item.applicable,
                    }
                    for item in items
                ]

        farmer_prices: Dict[str, Dict[str, Any]] = {}
        if request.farmer_prices_by_crop:
            for raw_crop, price_obj in request.farmer_prices_by_crop.items():
                profile = self.data_service.get_crop_profile(raw_crop)
                if profile is None:
                    raise ValueError(f"Unsupported crop '{raw_crop}' in farmer_prices_by_crop.")
                if profile.crop_name in farmer_prices:
                    raise ValueError(
                        f"Duplicate canonical crop entry '{raw_crop}' in farmer_prices_by_crop (resolves to '{profile.crop_id}')."
                    )
                farmer_prices[profile.crop_name] = {
                    "price": price_obj.price,
                    "unit": price_obj.canonical_downstream_unit(),
                }

        return crop_bounds, farmer_costs, farmer_prices

    def _build_soil_observation(
        self,
        *,
        field_name: str,
        value: Any,
        unit: str,
        request: DecisionPlanRequest,
        persisted_provenance: Optional[Dict[str, ProvenanceObservation[Any]]] = None,
    ) -> ProvenanceObservation[Any]:
        region = f"{request.state}/{request.district}"
        if persisted_provenance and field_name in persisted_provenance:
            return persisted_provenance[field_name]
        soil = request.soil_info
        if value is None:
            return missing_observation(
                unit=unit,
                missing_status=MissingDataStatus.NOT_PROVIDED,
                source=(soil.source if soil and soil.source else None),
                region=region,
                applicable_season=request.season,
                notes=f"{field_name} not provided by caller or persisted records.",
            )
        extra_notes: List[str] = []
        if soil and soil.evidence_type:
            extra_notes.append(f"evidence_type={soil.evidence_type}")
        if soil and soil.geographic_scope:
            extra_notes.append(f"scope={soil.geographic_scope}")
        if soil and soil.retrieved_at:
            extra_notes.append(f"retrieved_at={soil.retrieved_at}")
        if soil and soil.confidence:
            extra_notes.append(f"confidence={soil.confidence}")
        if soil and soil.limitations:
            extra_notes.extend(soil.limitations)

        resolved_quality = (
            soil.data_quality
            if soil is not None and soil.data_quality is not None
            else DataQuality.FARMER_PROVIDED
        )
        return ProvenanceObservation[Any](
            value=value,
            unit=unit,
            source=(soil.source if soil and soil.source else "Caller / API Request"),
            region=region,
            applicable_season=request.season,
            observation_date=(
                soil.observation_date if soil and soil.observation_date is not None else request.observation_date
            ),
            data_quality=resolved_quality,
            missing_status=MissingDataStatus.AVAILABLE,
            notes=" | ".join(extra_notes) if extra_notes else None,
        )

    def _collect_input_provenance(
        self,
        farm: FarmProfileSpec,
        *,
        request: Optional[DecisionPlanRequest] = None,
        persisted_provenance: Optional[Dict[str, ProvenanceObservation[Any]]] = None,
    ) -> Dict[str, ProvenanceObservation[Any]]:
        region = f"{farm.state}/{farm.district}"
        persisted = persisted_provenance or {}
        if "water_source" in persisted:
            water_source_obs = persisted["water_source"]
        elif farm.water.water_source:
            water_src_label = (
                request.water.source if request is not None and request.water.source else "Caller / API Request"
            )
            water_source_obs = ProvenanceObservation[Any](
                value=farm.water.water_source,
                unit="text",
                source=water_src_label,
                region=region,
                applicable_season=farm.season,
                observation_date=(
                    request.water.observation_date
                    if request is not None and request.water.observation_date is not None
                    else (request.observation_date if request is not None else None)
                ),
                data_quality=DataQuality.FARMER_PROVIDED,
                missing_status=MissingDataStatus.AVAILABLE,
                notes="Categorical water-source label only; does not assert seasonal irrigation availability or water volume.",
            )
        else:
            water_source_obs = missing_observation(
                unit="text",
                missing_status=MissingDataStatus.NOT_PROVIDED,
                region=region,
                applicable_season=farm.season,
                notes="Water source label not provided.",
            )

        provenance: Dict[str, ProvenanceObservation[Any]] = {
            "total_available_ha": farm.land.total_available_ha,
            "irrigation_available": farm.water.irrigation_available,
            "water_source": water_source_obs,
            "available_water": farm.water.available_water_m3,
            "effective_rainfall": farm.water.effective_rainfall_m3_per_ha,
            "soil_moisture_contribution": farm.water.soil_moisture_contribution_m3_per_ha,
        }
        if request is not None:
            provenance["soil_type"] = self._build_soil_observation(
                field_name="soil_type",
                value=farm.soil_type,
                unit="text",
                request=request,
                persisted_provenance=persisted,
            )
            provenance["soil_ph"] = self._build_soil_observation(
                field_name="soil_ph",
                value=farm.soil_ph,
                unit=CanonicalUnit.PH.value,
                request=request,
                persisted_provenance=persisted,
            )
            provenance["organic_carbon_pct"] = self._build_soil_observation(
                field_name="organic_carbon_pct",
                value=farm.organic_carbon_pct,
                unit=CanonicalUnit.PERCENT.value,
                request=request,
                persisted_provenance=persisted,
            )
        if farm.land.irrigable_ha is not None:
            provenance["irrigable_ha"] = farm.land.irrigable_ha
        if farm.budget is not None:
            provenance["available_budget"] = farm.budget.available_budget_inr
        else:
            provenance["available_budget"] = missing_observation(
                unit=CanonicalUnit.INR,
                missing_status=MissingDataStatus.NOT_PROVIDED,
                region=region,
                applicable_season=farm.season,
                notes="Optional budget constraint not configured.",
            )
        return provenance

    def plan_farm_decisions(
        self,
        request: DecisionPlanRequest,
        *,
        db: Optional[Session] = None,
        authorized_farmer_profile_id: Optional[int] = None,
        persisted_provenance: Optional[Dict[str, ProvenanceObservation[Any]]] = None,
    ) -> DecisionPlanResponse:
        """Runs validated M1-M4 feasibility, MCDA crop ranking, and LP/MILP farm allocation."""
        if authorized_farmer_profile_id is not None and authorized_farmer_profile_id <= 0:
            raise ValueError("authorized_farmer_profile_id must be a positive integer.")

        target_crops = self._resolve_target_crops(request.crops)
        farm_spec = self._build_farm_profile_spec(
            request,
            authorized_farmer_profile_id=authorized_farmer_profile_id,
            persisted_provenance=persisted_provenance,
        )
        crop_bounds, farmer_costs, farmer_prices = self._normalize_crop_inputs(request)
        prefs = request.preferences

        try:
            ranking_res: CropRankingResponse = self.ranking_engine.rank_crops(
                farm=farm_spec,
                crops=target_crops,
                weights=prefs.mcda_weights,
                farmer_costs_by_crop=farmer_costs or None,
                farmer_prices_by_crop=farmer_prices or None,
                allow_scale_of_finance_estimates=prefs.allow_scale_of_finance_estimates,
                allow_validated_forecast=prefs.allow_validated_forecast,
                preferred_market=prefs.preferred_market,
                mandi_distance_km=prefs.mandi_distance_km,
                marketable_yield_pct=prefs.marketable_yield_pct,
                additional_selling_cost_inr=prefs.additional_selling_cost_inr,
                min_viable_area_override_ha=farm_spec.land.farmer_min_viable_area_ha,
                run_sensitivity=prefs.run_sensitivity,
                db=db,
            )

            alloc_res: FarmAllocationResponse = self.allocation_engine.allocate_land(
                farm=farm_spec,
                crops=target_crops,
                crop_bounds=crop_bounds or None,
                include_conditional_crops=prefs.include_conditional_crops,
                mcda_weights=prefs.mcda_weights,
                farmer_costs_by_crop=farmer_costs or None,
                farmer_prices_by_crop=farmer_prices or None,
                allow_scale_of_finance_estimates=prefs.allow_scale_of_finance_estimates,
                allow_validated_forecast=prefs.allow_validated_forecast,
                preferred_market=prefs.preferred_market,
                mandi_distance_km=prefs.mandi_distance_km,
                marketable_yield_pct=prefs.marketable_yield_pct,
                additional_selling_cost_inr=prefs.additional_selling_cost_inr,
                min_viable_area_override_ha=farm_spec.land.farmer_min_viable_area_ha,
                run_sensitivity=prefs.run_sensitivity,
                ranking_response=ranking_res,
                db=db,
            )
        except Exception:
            logger.exception(
                "Decision orchestration failed for state=%s district=%s season=%s crops=%d",
                request.state,
                request.district,
                request.season,
                len(target_crops),
            )
            raise

        climate_scopes_provided: List[str] = []
        if farm_spec.current_weather is not None:
            climate_scopes_provided.append(farm_spec.current_weather.scope.value)
        if farm_spec.seasonal_climate_normal is not None:
            climate_scopes_provided.append(farm_spec.seasonal_climate_normal.scope.value)
        if farm_spec.crop_cycle_forecast is not None:
            climate_scopes_provided.append(farm_spec.crop_cycle_forecast.scope.value)

        input_provenance = self._collect_input_provenance(
            farm_spec,
            request=request,
            persisted_provenance=persisted_provenance,
        )

        collected_missing: List[str] = list(alloc_res.missing_inputs)
        if farm_spec.seasonal_climate_normal is None and farm_spec.crop_cycle_forecast is None:
            collected_missing.append("seasonal_climate_normal_or_crop_cycle_forecast")
        for rec in list(ranking_res.primary_ranked_crops) + list(ranking_res.conditional_ranked_crops):
            collected_missing.extend(rec.missing_inputs)
        for ex in ranking_res.excluded_crops:
            collected_missing.extend(ex.missing_inputs)

        collected_warnings: List[str] = list(alloc_res.warnings)
        for rec in list(ranking_res.primary_ranked_crops) + list(ranking_res.conditional_ranked_crops):
            collected_warnings.extend(rec.qualification_warnings)

        farm_context = FarmContextSummary(
            authorized_farmer_profile_id=authorized_farmer_profile_id,
            state=farm_spec.state,
            district=farm_spec.district,
            taluk=farm_spec.taluk,
            geo_id=request.geo_id,
            geo_type=request.geo_type,
            village=request.village,
            panchayat=request.panchayat,
            block=request.block,
            geo_resolution_status=request.geo_resolution_status,
            geo_match_method=request.geo_match_method,
            season=farm_spec.season,
            planting_month=farm_spec.planting_month,
            max_duration_days=farm_spec.max_duration_days,
            farm_area_ha=farm_spec.land.total_available_ha.value or 0.0,
            original_farm_area=request.farm_area,
            original_area_unit=request.area_unit,
            evaluated_crops=target_crops,
            risk_preference=farm_spec.risk_preference.preference,
            allow_scale_of_finance_estimates=prefs.allow_scale_of_finance_estimates,
            allow_validated_forecast=prefs.allow_validated_forecast,
            include_conditional_crops=prefs.include_conditional_crops,
            water_scope=farm_spec.water.water_area_scope,
            budget_scope=(
                farm_spec.budget.budget_area_scope
                if farm_spec.budget is not None
                else ObservationAreaScope.UNSPECIFIED
            ),
            climate_scopes_provided=climate_scopes_provided,
        )

        return DecisionPlanResponse(
            ranking_engine_version=ranking_res.ranking_engine_version,
            allocation_engine_version=alloc_res.allocation_engine_version,
            plan_status=alloc_res.solver_status.value,
            farm_context=farm_context,
            recommended_crop_id=ranking_res.recommended_crop_id,
            ranking=ranking_res,
            allocation=alloc_res,
            input_provenance=input_provenance,
            missing_inputs=_dedupe_preserve_order(collected_missing),
            warnings=_dedupe_preserve_order(collected_warnings),
            disclaimers=[
                ranking_res.disclaimer,
                alloc_res.disclaimer,
            ],
        )


decision_orchestration_service = DecisionOrchestrationService()


def infer_irrigation_from_water_source(water_source: Optional[str]) -> Optional[bool]:
    """Deprecated no-op retained for import compatibility.

    Descriptive water-source labels (Canal, Well, Pond, River, Rainfed, or
    negated labels like 'no irrigation' / 'non-irrigated') must never manufacture
    an operational irrigation_available assertion.
    """
    _ = water_source
    return None


def _pick_authoritative_plot_attribute(
    plots: List[Any],
    attr_name: str,
    label: str,
) -> tuple[Optional[str], Optional[str]]:
    """Resolve a single authoritative attribute across plots; warn cleanly when plots diverge."""
    candidates: List[tuple[float, str]] = []
    seen_lower: Dict[str, str] = {}
    for plot in plots:
        raw = getattr(plot, attr_name, None)
        cleaned = raw.strip() if isinstance(raw, str) else ""
        if not cleaned or cleaned.upper() in {"UNKNOWN", "NOT DETECTED", "UNAVAILABLE"}:
            continue
        acreage_val = getattr(plot, "acreage", None)
        weight = (
            float(acreage_val)
            if acreage_val is not None
            and not isinstance(acreage_val, bool)
            and math.isfinite(float(acreage_val))
            and float(acreage_val) > 0
            else 0.0
        )
        candidates.append((weight, cleaned))
        seen_lower.setdefault(cleaned.lower(), cleaned)

    if not candidates:
        return None, None
    if len(seen_lower) == 1:
        return next(iter(seen_lower.values())), None

    # Multiple distinct values across plots -> pick largest-acreage plot's value (first on tie)
    best_weight, best_value = max(candidates, key=lambda item: item[0])
    _ = best_weight
    distinct_list = ", ".join(seen_lower.values())
    warning = (
        f"Saved farm plots specify multiple {label} values ({distinct_list}); "
        f"using primary plot {label} '{best_value}'."
    )
    return best_value, warning


def summarize_saved_plots(plots: List[Any]) -> Dict[str, Any]:
    """Summarize persisted AgriculturalPlot rows without silently treating invalid areas as zero."""
    sum_acreage = 0.0
    invalid_area_plots: List[str] = []
    plot_summaries: List[Dict[str, Any]] = []

    for plot in plots:
        plot_label = getattr(plot, "plot_name", None) or f"Plot #{getattr(plot, 'id', '?')}"
        raw_acreage = getattr(plot, "acreage", None)
        stored_area_ha = getattr(plot, "area_ha", None)
        method = getattr(plot, "measurement_method", None)
        source = getattr(plot, "measurement_source", None)
        farmer_confirmed = bool(getattr(plot, "farmer_confirmed", False))
        sanitized_acreage: Optional[float] = None
        area_ha: Optional[float] = None

        if raw_acreage is None or isinstance(raw_acreage, bool):
            invalid_area_plots.append(f"{plot_label} (missing)")
        else:
            try:
                acreage_float = float(raw_acreage)
            except (TypeError, ValueError):
                invalid_area_plots.append(f"{plot_label} (invalid)")
            else:
                if not math.isfinite(acreage_float):
                    invalid_area_plots.append(f"{plot_label} (non-finite)")
                elif acreage_float <= 0.0:
                    sanitized_acreage = acreage_float
                    invalid_area_plots.append(f"{plot_label} (non-positive={acreage_float})")
                else:
                    sanitized_acreage = acreage_float
                    sum_acreage += acreage_float
                    if (
                        farmer_confirmed
                        and method in ("MANUAL_MAP", "GPS_WALK")
                        and stored_area_ha is not None
                        and math.isfinite(float(stored_area_ha))
                        and float(stored_area_ha) > 0.0
                    ):
                        area_ha = round(float(stored_area_ha), 6)
                    else:
                        area_ha = round(area_to_hectares(acreage_float, "acres"), 6)

        plot_summaries.append(
            {
                "id": plot.id,
                "plot_name": plot.plot_name,
                "acreage": sanitized_acreage,
                "area_ha": area_ha,
                "area_sq_m": getattr(plot, "area_sq_m", None),
                "area_cents": getattr(plot, "area_cents", None),
                "perimeter_m": getattr(plot, "perimeter_m", None),
                "soil_type": getattr(plot, "soil_type", None),
                "water_source": getattr(plot, "water_source", None),
                "latitude": getattr(plot, "latitude", None),
                "longitude": getattr(plot, "longitude", None),
                "boundary_geojson": getattr(plot, "boundary_geojson", None),
                "measurement_method": method,
                "measurement_source": source,
                "measured_at": getattr(plot, "measured_at", None),
                "gps_accuracy_metadata": getattr(plot, "gps_accuracy_metadata", None),
                "calculation_version": getattr(plot, "calculation_version", None),
                "farmer_confirmed": farmer_confirmed,
                "farmer_confirmed_at": getattr(plot, "farmer_confirmed_at", None),
                "geo_id": getattr(plot, "geo_id", None),
                "official_survey_verified": bool(getattr(plot, "official_survey_verified", False)),
                "crop_sowed": getattr(plot, "crop_sowed", None),
                "current_crop": getattr(plot, "current_crop", None),
                "sowed_at": getattr(plot, "sowed_at", None),
                "crops_currently_grown": (
                    [plot.current_crop]
                    if getattr(plot, "crop_sowed", None) is True and getattr(plot, "current_crop", None)
                    else []
                ),
            }
        )

    warnings: List[str] = []
    if not plots:
        total_acreage: Optional[float] = 0.0
        total_area_ha: Optional[float] = 0.0
        farm_area_complete = False
        area_is_authoritative = False
    elif invalid_area_plots:
        total_acreage = None
        total_area_ha = None
        farm_area_complete = False
        area_is_authoritative = False
        warnings.append(
            "Saved farm plot portfolio area is incomplete ("
            + "; ".join(invalid_area_plots)
            + "); partial plot sum is not used as authoritative total farm area."
        )
    else:
        total_acreage = round(sum_acreage, 6)
        total_area_ha = round(area_to_hectares(total_acreage, "acres"), 6)
        farm_area_complete = True
        area_is_authoritative = True

    default_soil_type, soil_warn = _pick_authoritative_plot_attribute(plots, "soil_type", "soil_type")
    default_water_source, water_warn = _pick_authoritative_plot_attribute(
        plots, "water_source", "water_source"
    )

    if soil_warn:
        warnings.append(soil_warn)
    if water_warn:
        warnings.append(water_warn)

    return {
        "plots": plot_summaries,
        "total_acreage": total_acreage,
        "total_area_ha": total_area_ha,
        "farm_area_complete": farm_area_complete,
        "area_is_authoritative": area_is_authoritative,
        "invalid_area_plots": invalid_area_plots,
        "default_soil_type": default_soil_type,
        "default_water_source": default_water_source,
        "irrigation_available_inferred": None,
        "warnings": warnings,
    }


def get_latest_soil_health_card(db: Session, farmer_profile_id: int) -> Optional[FarmerSoilHealthCard]:
    """Return the most recent Soil Health Card owned by farmer_profile_id (dated cards first)."""
    return (
        db.query(FarmerSoilHealthCard)
        .filter(FarmerSoilHealthCard.farmer_profile_id == farmer_profile_id)
        .order_by(FarmerSoilHealthCard.issue_date.desc().nulls_last(), FarmerSoilHealthCard.id.desc())
        .first()
    )


def apply_authoritative_farm_profile(
    request: DecisionPlanRequest,
    *,
    profile: Any,
    db: Session,
    soil_already_resolved: bool = False,
) -> tuple[DecisionPlanRequest, List[str], Dict[str, ProvenanceObservation[Any]]]:
    """Overlay persisted FarmerProfile, plot, and Soil Health Card authority onto a request.

    Preserves missing DB attributes cleanly without fabricating synthetic data or
    irrigation assertions, tracks per-field persisted provenance, and re-validates
    area-dependent constraints against authoritative farm area.
    """
    notes: List[str] = []
    persisted_provenance: Dict[str, ProvenanceObservation[Any]] = {}
    plots = list(getattr(profile, "plots", None) or [])
    plot_summary = summarize_saved_plots(plots)
    notes.extend(plot_summary["warnings"])

    # Auto-recommendation already resolved soil for this particular plot.
    # A newer card for another plot must never replace those observations.
    latest_shc = None if soil_already_resolved else get_latest_soil_health_card(db, profile.id)

    payload = request.model_dump()
    req_fields = set(request.model_fields_set)

    # 1. Geographic location authority (persisted profile wins over conflicting request values)
    persisted_state = (getattr(profile, "state", None) or "").strip()
    if persisted_state:
        if "state" in req_fields and request.state.strip().lower() != persisted_state.lower():
            notes.append(
                f"Persisted farmer profile state '{persisted_state}' overrode request state '{request.state}'."
            )
        payload["state"] = persisted_state

    persisted_district = (getattr(profile, "district", None) or "").strip()
    if persisted_district:
        if "district" in req_fields and request.district.strip().lower() != persisted_district.lower():
            notes.append(
                f"Persisted farmer profile district '{persisted_district}' overrode request district '{request.district}'."
            )
        payload["district"] = persisted_district

    persisted_taluk = (getattr(profile, "sub_district", None) or "").strip()
    if persisted_taluk:
        if (
            "taluk" in req_fields
            and request.taluk
            and request.taluk.strip().lower() != persisted_taluk.lower()
        ):
            notes.append(
                f"Persisted farmer profile sub_district '{persisted_taluk}' overrode request taluk '{request.taluk}'."
            )
        payload["taluk"] = persisted_taluk

    region = f"{payload['state']}/{payload['district']}"

    # 2. Land area authority (apply ONLY when all saved plots have valid positive acreage)
    if plot_summary["area_is_authoritative"]:
        total_acreage = float(plot_summary["total_acreage"])
        persisted_ha = float(plot_summary["total_area_ha"])
        req_farm_ha = request.normalized_farm_area_ha()
        confirmed_mapped_methods = sorted(
            {
                str(p.get("measurement_method"))
                for p in plot_summary["plots"]
                if p.get("farmer_confirmed") and p.get("measurement_method") in ("MANUAL_MAP", "GPS_WALK")
            }
        )
        unconfirmed_mapped_count = sum(
            1
            for p in plot_summary["plots"]
            if p.get("boundary_geojson") is not None and not p.get("farmer_confirmed")
        )
        method_tag = (
            f"confirmed geodesic measurement ({', '.join(confirmed_mapped_methods)})"
            if confirmed_mapped_methods
            else "farmer-entered acreage"
        )
        land_note = (
            f"Derived from {len(plots)} persisted AgriculturalPlot record(s) for FarmerProfile #{profile.id} "
            f"using {method_tag}."
        )
        if unconfirmed_mapped_count > 0:
            land_note += (
                f" ({unconfirmed_mapped_count} plot(s) have unconfirmed boundary drafts; "
                "using previously confirmed/entered acreage until farmer confirmation.)"
            )
        if abs(req_farm_ha - persisted_ha) > 1e-4:
            override_msg = (
                f"Persisted farm plot area ({total_acreage:.4f} acres / {persisted_ha:.4f} ha, {method_tag}) "
                f"overrode request farm_area ({request.farm_area} {request.area_unit})."
            )
            notes.append(override_msg)
            land_note = override_msg

        if not payload.get("geo_id"):
            plot_geo_ids = [p.get("geo_id") for p in plot_summary["plots"] if p.get("geo_id")]
            if plot_geo_ids:
                payload["geo_id"] = plot_geo_ids[0]

        payload["farm_area"] = total_acreage
        payload["area_unit"] = "acres"
        persisted_provenance["total_available_ha"] = ProvenanceObservation[float](
            value=persisted_ha,
            unit=CanonicalUnit.HECTARE.value,
            source=f"Persisted FarmerProfile #{profile.id} AgriculturalPlots ({len(plots)} plot(s); {method_tag})",
            region=region,
            applicable_season=request.season,
            observation_date=request.observation_date,
            data_quality=DataQuality.FARMER_PROVIDED if confirmed_mapped_methods else DataQuality.HISTORICAL,
            missing_status=MissingDataStatus.AVAILABLE,
            original_value=total_acreage,
            original_unit="acres",
            conversion_method="geodesic_wgs84" if confirmed_mapped_methods else "area_to_hectares",
            notes=land_note,
        )
    elif not plots:
        notes.append(
            "No persisted farm plots found for farmer profile; preserving request farm_area."
        )
    else:
        notes.append(
            "Persisted plot portfolio area is incomplete or invalid; preserving request farm_area without using a partial sum."
        )

    # 3. Soil authority (saved plot soil_type + latest Soil Health Card pH/OC)
    soil_payload: Optional[Dict[str, Any]] = dict(payload["soil_info"]) if payload.get("soil_info") else None
    saved_soil_type = plot_summary["default_soil_type"]
    if saved_soil_type:
        soil_type_note = f"Persisted AgriculturalPlot soil_type '{saved_soil_type}' for FarmerProfile #{profile.id}."
        if soil_payload is None:
            soil_payload = {}
        elif soil_payload.get("soil_type") and soil_payload["soil_type"].strip().lower() != saved_soil_type.lower():
            override_msg = (
                f"Persisted plot soil_type '{saved_soil_type}' overrode request soil_type '{soil_payload['soil_type']}'."
            )
            notes.append(override_msg)
            soil_type_note = override_msg
        soil_payload["soil_type"] = saved_soil_type
        persisted_provenance["soil_type"] = ProvenanceObservation[str](
            value=saved_soil_type,
            unit="text",
            source=f"Persisted FarmerProfile #{profile.id} AgriculturalPlots",
            region=region,
            applicable_season=request.season,
            data_quality=DataQuality.HISTORICAL,
            missing_status=MissingDataStatus.AVAILABLE,
            notes=soil_type_note,
        )

    if latest_shc is not None:
        raw_issue = getattr(latest_shc, "issue_date", None)
        shc_obs_date: Optional[date] = (
            raw_issue.date() if isinstance(raw_issue, datetime) else raw_issue
        )
        lab_suffix = f" ({latest_shc.testing_lab_name})" if getattr(latest_shc, "testing_lab_name", None) else ""
        shc_source = f"Persisted FarmerSoilHealthCard #{latest_shc.id}{lab_suffix}"

        if latest_shc.ph_level is not None:
            if soil_payload is None:
                soil_payload = {}
            ph_val = float(latest_shc.ph_level)
            ph_note = f"Laboratory soil pH from {shc_source}."
            if soil_payload.get("soil_ph") is not None and abs(float(soil_payload["soil_ph"]) - ph_val) > 1e-3:
                override_msg = (
                    f"Persisted Soil Health Card soil_ph ({ph_val}) overrode request soil_ph ({soil_payload['soil_ph']})."
                )
                notes.append(override_msg)
                ph_note = override_msg
            soil_payload["soil_ph"] = ph_val
            persisted_provenance["soil_ph"] = ProvenanceObservation[float](
                value=ph_val,
                unit=CanonicalUnit.PH.value,
                source=shc_source,
                region=region,
                applicable_season=request.season,
                observation_date=shc_obs_date,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                notes=ph_note,
            )

        if latest_shc.organic_carbon_percent is not None:
            if soil_payload is None:
                soil_payload = {}
            oc_val = float(latest_shc.organic_carbon_percent)
            oc_note = f"Laboratory organic carbon (%) from {shc_source}."
            if (
                soil_payload.get("organic_carbon_pct") is not None
                and abs(float(soil_payload["organic_carbon_pct"]) - oc_val) > 1e-3
            ):
                override_msg = (
                    f"Persisted Soil Health Card organic_carbon_pct ({oc_val}) "
                    f"overrode request organic_carbon_pct ({soil_payload['organic_carbon_pct']})."
                )
                notes.append(override_msg)
                oc_note = override_msg
            soil_payload["organic_carbon_pct"] = oc_val
            persisted_provenance["organic_carbon_pct"] = ProvenanceObservation[float](
                value=oc_val,
                unit=CanonicalUnit.PERCENT.value,
                source=shc_source,
                region=region,
                applicable_season=request.season,
                observation_date=shc_obs_date,
                data_quality=DataQuality.HISTORICAL,
                missing_status=MissingDataStatus.AVAILABLE,
                notes=oc_note,
            )

        if soil_payload is not None:
            if not soil_payload.get("source") and (
                latest_shc.ph_level is not None or latest_shc.organic_carbon_percent is not None
            ):
                soil_payload["source"] = shc_source
            if soil_payload.get("observation_date") is None and shc_obs_date is not None:
                soil_payload["observation_date"] = shc_obs_date

    if soil_payload is not None:
        SoilObservationInput.model_validate(soil_payload)
        payload["soil_info"] = soil_payload

    # 4. Categorical water_source authority ONLY (never infer/overwrite operational irrigation_available)
    water_payload: Dict[str, Any] = dict(payload.get("water") or {})
    saved_water_source = plot_summary["default_water_source"]
    if saved_water_source:
        req_ws = water_payload.get("water_source")
        ws_note = (
            "Descriptive categorical water-source label from persisted AgriculturalPlot; "
            "does not imply seasonal water availability or volume."
        )
        if req_ws and req_ws.strip().lower() != saved_water_source.lower():
            override_msg = (
                f"Persisted plot water_source '{saved_water_source}' overrode request water_source '{req_ws}'."
            )
            notes.append(override_msg)
            ws_note = f"{override_msg} {ws_note}"
        water_payload["water_source"] = saved_water_source
        persisted_provenance["water_source"] = ProvenanceObservation[str](
            value=saved_water_source,
            unit="text",
            source=f"Persisted FarmerProfile #{profile.id} AgriculturalPlots",
            region=region,
            applicable_season=request.season,
            data_quality=DataQuality.HISTORICAL,
            missing_status=MissingDataStatus.AVAILABLE,
            notes=ws_note,
        )
    WaterPlanInput.model_validate(water_payload)
    payload["water"] = water_payload

    # Re-validate full DecisionPlanRequest against authoritative farm_area (raises ValueError -> HTTP 422 on mismatch)
    effective_request = DecisionPlanRequest.model_validate(payload)
    return effective_request, _dedupe_preserve_order(notes), persisted_provenance


