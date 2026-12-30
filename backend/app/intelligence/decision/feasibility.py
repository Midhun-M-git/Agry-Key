"""Deterministic Crop Feasibility Engine (Milestone 2 — Reviewed & Corrected).

Evaluates hard agronomic/resource constraints separately from soft preferences,
material uncertainties, and missing evidence.

Key scientific safeguards:
- Separates total crop water demand, effective rainfall, soil moisture contribution,
  actual irrigation requirement, and available farm irrigation water.
- Never assumes total crop water demand equals irrigation requirement when effective
  rainfall is unknown, and never treats missing water as zero.
- Separates current weather snapshots from seasonal climate normals and crop-cycle forecasts;
  a single current weather reading never rejects an entire season.
- Separates recommended plot size from verified minimum viable area; recommendations do not
  trigger biological infeasibility.
- Requires verified evidence across material constraints before returning FEASIBLE.
"""

import math
from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality
from app.intelligence.decision.catalog_adapter import CropCatalogAdapter, crop_catalog_adapter
from app.intelligence.decision.models import (
    ClimateObservationScope,
    ClimateWindowInput,
    ConstraintCategory,
    ConstraintEvaluation,
    Crop,
    CropFeasibilityResult,
    FarmProfileSpec,
    FeasibilityStatus,
    MissingDataStatus,
    ObservationAreaScope,
    ProvenanceObservation,
    WaterBalanceBreakdown,
    missing_observation,
)
from app.intelligence.decision.units import (
    CanonicalUnit,
    UnitConversionError,
    millimetres_to_m3_per_ha,
    resolve_water_supply_observation,
)
from app.services.agricultural_data_service import AgriculturalDataService, agricultural_data_service
from app.services.crop_suitability_service import CropSuitabilityService, crop_suitability_service
from app.services.cultivation_cost_service import CultivationCostService, cultivation_cost_service


class CropFeasibilityEngine:
    """Deterministic constraint evaluator returning FEASIBLE / CONDITIONALLY_FEASIBLE / INFEASIBLE / INSUFFICIENT_DATA."""

    ENGINE_VERSION = "feasibility-v1.1"
    MIN_REQUIRED_AGRONOMIC_CHECKS = 2

    def __init__(
        self,
        *,
        catalog_adapter: Optional[CropCatalogAdapter] = None,
        data_service: Optional[AgriculturalDataService] = None,
        suitability_service: Optional[CropSuitabilityService] = None,
        cost_service: Optional[CultivationCostService] = None,
    ):
        self.catalog_adapter = catalog_adapter or crop_catalog_adapter
        self.data_service = data_service or agricultural_data_service
        self.suitability_service = suitability_service or crop_suitability_service
        self.cost_service = cost_service or cultivation_cost_service

    @staticmethod
    def _resolve_climate_sources(
        farm: FarmProfileSpec,
        context: Dict[str, Any],
    ) -> Tuple[Optional[ClimateWindowInput], Optional[ClimateWindowInput]]:
        """Separates growing-period climate evidence (normal/forecast) from snapshot weather."""
        seasonal_window = farm.crop_cycle_forecast or farm.seasonal_climate_normal
        current_window = farm.current_weather

        # Check legacy unscoped fields with explicit scope if provided
        if seasonal_window is None and farm.climate_observation_scope in (
            ClimateObservationScope.HISTORICAL_SEASONAL_NORMAL,
            ClimateObservationScope.CROP_CYCLE_FORECAST,
        ):
            if farm.temperature_c is not None or farm.rainfall_mm is not None:
                seasonal_window = ClimateWindowInput(
                    scope=farm.climate_observation_scope,
                    temperature_c=farm.temperature_c,
                    rainfall_mm=farm.rainfall_mm,
                    humidity_pct=farm.humidity_pct,
                    source="Farmer / Caller Seasonal Climate Input",
                )

        if current_window is None and farm.climate_observation_scope in (
            None,
            ClimateObservationScope.CURRENT_WEATHER,
            ClimateObservationScope.UNSPECIFIED,
        ):
            if farm.temperature_c is not None or farm.rainfall_mm is not None:
                current_window = ClimateWindowInput(
                    scope=farm.climate_observation_scope or ClimateObservationScope.CURRENT_WEATHER,
                    temperature_c=farm.temperature_c,
                    rainfall_mm=farm.rainfall_mm,
                    humidity_pct=farm.humidity_pct,
                    source="Unscoped / Current Weather Input",
                )

        # If DB historical weather observations filled context (and farm did not supply seasonal normal), treat as historical sample, NOT full-season normal
        if current_window is None and seasonal_window is None:
            ctx_temp = context.get("temperature_c")
            ctx_rain = context.get("rainfall_mm")
            if ctx_temp is not None or ctx_rain is not None:
                current_window = ClimateWindowInput(
                    scope=ClimateObservationScope.UNSPECIFIED,
                    temperature_c=ctx_temp,
                    rainfall_mm=ctx_rain,
                    humidity_pct=context.get("humidity_pct"),
                    source="DB Historical Weather Sample (partial period)",
                )

        return seasonal_window, current_window

    def evaluate_crop(
        self,
        *,
        crop_name: str,
        farm: FarmProfileSpec,
        cost_per_ha_inr: Optional[float] = None,
        min_viable_area_override_ha: Optional[float] = None,
        allow_scale_of_finance_estimates: bool = False,
        db: Optional[Session] = None,
    ) -> CropFeasibilityResult:
        """Evaluates hard constraints, conditional preferences, water balance, and material gaps."""
        crop: Optional[Crop] = self.catalog_adapter.to_canonical_crop(
            crop_name,
            state=farm.state,
            district=farm.district,
        )
        if crop is None:
            region_label = f"{farm.district}, {farm.state}".strip(", ") or farm.state
            return CropFeasibilityResult(
                crop_id=crop_name.strip().lower().replace(" ", "_"),
                crop_name=crop_name,
                status=FeasibilityStatus.INSUFFICIENT_DATA,
                region_verification=(
                    "VERIFIED" if self.catalog_adapter.is_region_verified(farm.state) else "UNVERIFIED"
                ),
                region=region_label,
                feasible_max_area_ha=None,
                missing_inputs=["documented_crop_profile"],
                reasons=[f"No verified agronomic profile exists for '{crop_name}' in the crop catalog."],
                evidence_confidence="INSUFFICIENT",
                engine_version=self.ENGINE_VERSION,
            )

        area_ha = farm.land.total_available_ha.value
        irrig_avail = farm.water.irrigation_available.value
        avail_irrig_water_m3: Optional[float] = None
        avail_irrig_per_ha_m3: Optional[float] = None
        water_supply_unit_error: Optional[str] = None
        water_scope_error: Optional[Tuple[str, str, Optional[str]]] = None
        water_pool_basis_note: str = ""
        water_supply_norm_meta: Optional[Dict[str, Any]] = None
        water_obs = farm.water.available_water_m3
        if water_obs.is_available and water_obs.value is not None:
            if not math.isfinite(float(water_obs.value)) or float(water_obs.value) < 0:
                water_supply_unit_error = (
                    f"Irrigation water observation value must be finite and non-negative, got {water_obs.value}."
                )
            else:
                try:
                    w_mode, w_val, w_canon_unit = resolve_water_supply_observation(
                        water_obs.value,
                        water_obs.unit,
                    )
                    w_scope = farm.water.water_area_scope
                    if w_mode == "per_ha":
                        if w_scope == ObservationAreaScope.PER_TOTAL_FARM_HA:
                            # Scope equation (matches M4 allocation.py & M2 budget PER_TOTAL_FARM_HA):
                            # Total available water pool (m3) = water allowance rate (m3/ha) * total farm area (ha)
                            if area_ha is None or not math.isfinite(float(area_ha)) or float(area_ha) <= 0:
                                water_scope_error = (
                                    "total_available_ha",
                                    "Per-total-farm-hectare irrigation water (m3/ha) requires verified positive total farm area (ha); refusing to fabricate a farm pool.",
                                    CanonicalUnit.HECTARE.value,
                                )
                            else:
                                avail_irrig_water_m3 = round(float(w_val) * float(area_ha), 4)
                                avail_irrig_per_ha_m3 = None
                                water_pool_basis_note = (
                                    f" (derived from {float(w_val):,.1f} {w_canon_unit} × {float(area_ha):.4f} ha total farm)"
                                )
                                water_supply_norm_meta = {
                                    "original_value": water_obs.value,
                                    "original_unit": water_obs.unit,
                                    "normalized_rate_value": float(w_val),
                                    "normalized_rate_unit": w_canon_unit,
                                    "water_area_scope": w_scope.value,
                                    "total_farm_area_ha": float(area_ha),
                                    "derived_total_water_m3": avail_irrig_water_m3,
                                    "derived_total_water_unit": CanonicalUnit.CUBIC_METRE.value,
                                }
                        elif w_scope == ObservationAreaScope.PER_CULTIVATED_HA:
                            avail_irrig_per_ha_m3 = float(w_val)
                            avail_irrig_water_m3 = None
                        else:
                            water_scope_error = (
                                "water_area_scope",
                                (
                                    f"Per-hectare irrigation water unit '{water_obs.unit}' lacks explicit area denominator scope "
                                    "(expected PER_TOTAL_FARM_HA or PER_CULTIVATED_HA); refusing to infer total farm area."
                                ),
                                water_obs.unit,
                            )
                    else:
                        if w_scope in (
                            ObservationAreaScope.PER_TOTAL_FARM_HA,
                            ObservationAreaScope.PER_CULTIVATED_HA,
                        ):
                            water_scope_error = (
                                "water_area_scope",
                                f"Farm water volume unit '{water_obs.unit}' conflicts with declared water_area_scope '{w_scope.value}'.",
                                water_obs.unit,
                            )
                        else:
                            avail_irrig_water_m3 = float(w_val)
                except UnitConversionError as exc:
                    water_supply_unit_error = str(exc)
        water_budget_configured = farm.water.is_water_budget_configured
        budget_configured = farm.budget is not None and farm.budget.is_configured
        duration_configured = farm.max_duration_days is not None

        configured_constraints: List[str] = ["agronomy", "climate", "land_availability_ha"]
        if water_budget_configured:
            configured_constraints.append("volumetric_water_budget")
        if duration_configured:
            configured_constraints.append("cultivation_duration_days")
        if budget_configured:
            configured_constraints.append("budget_inr")

        optional_unconfigured: List[str] = []
        if not water_budget_configured:
            optional_unconfigured.append("volumetric_water_budget")
        if not duration_configured:
            optional_unconfigured.append("cultivation_duration_days")
        if not budget_configured:
            optional_unconfigured.append("budget_inr")

        seasonal_climate, snapshot_climate = self._resolve_climate_sources(farm, {})
        primary_temp_for_suit = (
            seasonal_climate.temperature_c
            if seasonal_climate and seasonal_climate.temperature_c is not None
            else (snapshot_climate.temperature_c if snapshot_climate else farm.temperature_c)
        )
        primary_rain_for_suit = (
            seasonal_climate.rainfall_mm
            if seasonal_climate and seasonal_climate.rainfall_mm is not None
            else (snapshot_climate.rainfall_mm if snapshot_climate else farm.rainfall_mm)
        )

        context = self.data_service.resolve_environmental_context(
            state=farm.state,
            district=farm.district,
            taluk=farm.taluk,
            season=farm.season,
            soil_type=farm.soil_type,
            soil_ph=farm.soil_ph,
            nitrogen_kg_ha=farm.nitrogen_kg_ha,
            phosphorus_kg_ha=farm.phosphorus_kg_ha,
            potassium_kg_ha=farm.potassium_kg_ha,
            organic_carbon_pct=farm.organic_carbon_pct,
            drainage=farm.drainage,
            irrigation_available=irrig_avail,
            water_source=farm.water.water_source,
            rainfall_mm=primary_rain_for_suit,
            temperature_c=primary_temp_for_suit,
            humidity_pct=farm.humidity_pct,
            area_ha=area_ha,
            farmer_profile_id=farm.farmer_profile_id,
            use_regional_soil_estimate=farm.use_regional_soil_estimate,
            soil_data_quality=farm.soil_data_quality.value if farm.soil_data_quality else None,
            soil_source_label=farm.soil_source,
            soil_evidence_type=farm.soil_evidence_type,
            soil_observation_date=farm.soil_observation_date,
            soil_retrieved_at=farm.soil_retrieved_at,
            soil_geographic_scope=farm.soil_geographic_scope,
            soil_confidence=farm.soil_confidence,
            soil_limitations=farm.soil_limitations,
            db=db,
        )
        # Re-resolve climate after DB weather context lookup if needed
        seasonal_climate, snapshot_climate = self._resolve_climate_sources(farm, context)

        # 1. Regional applicability — fail closed before any Kerala catalog parameter evaluation
        db_bench = self.data_service.get_db_yield_and_suitability_benchmarks(
            db, crop.crop_name, context["state"], context["district"]
        )
        region_verified = self.catalog_adapter.is_region_verified(context["state"]) or bool(
            db_bench.get("suitability_rows")
        )
        region_label = f"{context['district']}, {context['state']}".strip(", ") or context["state"]
        if not region_verified:
            state_name = context["state"]
            reason = (
                f"No verified agronomic profile exists for '{state_name}'. "
                "Advice is only available for regions with a verified crop catalog."
            )
            ev = ConstraintEvaluation(
                constraint_name="regional_applicability",
                category=ConstraintCategory.MISSING_EVIDENCE,
                outcome="UNKNOWN",
                reason=reason,
                observed_value=region_label,
                threshold="Kerala or DB regional CropSuitability",
                source="CropCatalogAdapter",
            )
            return CropFeasibilityResult(
                crop_id=crop.crop_id,
                crop_name=crop.crop_name,
                status=FeasibilityStatus.INSUFFICIENT_DATA,
                region_verification="UNVERIFIED",
                region=region_label,
                feasible_max_area_ha=None,
                unknown_constraints=[ev],
                missing_inputs=["regional_crop_validation"],
                reasons=[reason],
                suitability_score=None,
                suitability_grade=None,
                evidence_confidence="INSUFFICIENT",
                data_provenance={
                    "environmental_context_provenance": context.get("provenance", {}),
                    "crop_catalog_citations": list(crop.agronomic_requirements.source_citations),
                },
                engine_version=self.ENGINE_VERSION,
            )

        suit_res = self.suitability_service.evaluate_crop(crop.crop_name, context=context, db=db)

        req = crop.agronomic_requirements
        soil_spec = req.soil_suitability
        water_spec = req.water_requirement

        hard_failures: List[ConstraintEvaluation] = []
        conditionals: List[ConstraintEvaluation] = []
        passed: List[ConstraintEvaluation] = []
        unknowns: List[ConstraintEvaluation] = []
        missing_inputs: List[str] = list(suit_res.get("missing_inputs", []))
        portfolio_dependent_constraints: List[str] = []
        core_checks_observed = 0
        feasible_max_area: Optional[float] = area_ha

        def record(ev: ConstraintEvaluation) -> None:
            if ev.outcome == "FAIL":
                hard_failures.append(ev)
            elif ev.outcome == "CONDITIONAL":
                conditionals.append(ev)
            elif ev.outcome == "PASS":
                passed.append(ev)
            else:
                unknowns.append(ev)

        def record_unknown(name: str, reason: str, unit: Optional[str] = None, source: Optional[str] = None) -> None:
            missing_inputs.append(name)
            record(ConstraintEvaluation(
                constraint_name=name,
                category=ConstraintCategory.MISSING_EVIDENCE,
                outcome="UNKNOWN",
                reason=reason,
                unit=unit,
                source=source,
            ))

        record(ConstraintEvaluation(
            constraint_name="regional_applicability",
            category=ConstraintCategory.HARD_CONSTRAINT,
            outcome="PASS",
            reason=f"Verified regional agronomic data applies to {context['state']}.",
            observed_value=context["state"],
            source="KAU / DES Kerala" if self.catalog_adapter.is_region_verified(context["state"]) else "Verified DB CropSuitability",
        ))

        # 2. Growing season & planting window
        season = context.get("season")
        if season is None:
            record_unknown(
                "growing_season",
                f"Growing season not specified; cannot verify seasonal fit for {crop.crop_name}.",
                source="KAU Package of Practices",
            )
        else:
            core_checks_observed += 1
            if season in req.suitable_seasons:
                record(ConstraintEvaluation(
                    constraint_name="growing_season",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="PASS",
                    reason=f"Season '{season}' is a primary recommended growing season for {crop.crop_name}.",
                    observed_value=season,
                    threshold=list(req.suitable_seasons),
                    source="KAU Package of Practices",
                ))
            elif season in req.secondary_seasons:
                record(ConstraintEvaluation(
                    constraint_name="growing_season",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Season '{season}' is secondary/marginal for {crop.crop_name}; requires supplemental "
                        f"moisture/variety selection (primary: {', '.join(req.suitable_seasons)})."
                    ),
                    observed_value=season,
                    threshold=list(req.suitable_seasons),
                    source="KAU Package of Practices",
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="growing_season",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=(
                        f"Season '{season}' is agronomically incompatible with {crop.crop_name} "
                        f"(valid: {', '.join(req.suitable_seasons + req.secondary_seasons)})."
                    ),
                    observed_value=season,
                    threshold=list(req.suitable_seasons + req.secondary_seasons),
                    source="KAU Package of Practices",
                ))

        if farm.planting_month is not None and req.season_specs:
            matching_specs = [
                s for s in req.season_specs
                if (season is None or s.season_name == season) and s.planting_months
            ]
            if matching_specs:
                valid_months = sorted({m for s in matching_specs for m in (s.planting_months or ())})
                if farm.planting_month in valid_months:
                    record(ConstraintEvaluation(
                        constraint_name="planting_window",
                        category=ConstraintCategory.SOFT_PREFERENCE,
                        outcome="PASS",
                        reason=f"Planting month {farm.planting_month} aligns with KAU recommended window.",
                        observed_value=farm.planting_month,
                        threshold=valid_months,
                        source="KAU Package of Practices",
                    ))
                else:
                    record(ConstraintEvaluation(
                        constraint_name="planting_window",
                        category=ConstraintCategory.SOFT_PREFERENCE,
                        outcome="CONDITIONAL",
                        reason=(
                            f"Planting month {farm.planting_month} falls outside standard KAU planting months "
                            f"{valid_months} for {crop.crop_name}; timely sowing or irrigation adjustment required."
                        ),
                        observed_value=farm.planting_month,
                        threshold=valid_months,
                        source="KAU Package of Practices",
                    ))

        # 3. Soil type compatibility
        soil_type = context.get("soil_type")
        # The onboarding form also accepts colour alone. It establishes
        # neither a texture match (e.g. red loam) nor an incompatibility.
        if soil_type in (None, "RED", "BLACK", "RED_SOIL", "BLACK_SOIL"):
            record_unknown("soil_type", "Soil texture unconfirmed; field soil verification required.")
        else:
            core_checks_observed += 1
            if soil_type in soil_spec.preferred_soils:
                record(ConstraintEvaluation(
                    constraint_name="soil_type",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="PASS",
                    reason=f"Soil type '{soil_type}' is preferred for {crop.crop_name}.",
                    observed_value=soil_type,
                    threshold=list(soil_spec.preferred_soils),
                    source=soil_spec.source,
                ))
            elif soil_type in soil_spec.tolerable_soils:
                record(ConstraintEvaluation(
                    constraint_name="soil_type",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=f"Soil type '{soil_type}' is tolerable (not ideal) for {crop.crop_name}; soil amendment advised.",
                    observed_value=soil_type,
                    threshold=list(soil_spec.preferred_soils),
                    source=soil_spec.source,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="soil_type",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=(
                        f"Soil type '{soil_type}' is incompatible with {crop.crop_name} "
                        f"(supported: {', '.join(soil_spec.preferred_soils + soil_spec.tolerable_soils)})."
                    ),
                    observed_value=soil_type,
                    threshold=list(soil_spec.preferred_soils + soil_spec.tolerable_soils),
                    source=soil_spec.source,
                ))

        # 4. Soil pH compatibility (missing pH NEVER rejects)
        soil_ph = context.get("soil_ph")
        if soil_ph is None:
            record_unknown(
                "soil_ph",
                f"Soil pH is unknown; {crop.crop_name} requires lab/SHC pH check ({soil_spec.ph_optimal[0]:.1f}-{soil_spec.ph_optimal[1]:.1f} optimal).",
                unit=CanonicalUnit.PH.value,
                source=soil_spec.source,
            )
        else:
            core_checks_observed += 1
            tol_lo, tol_hi = soil_spec.ph_tolerable
            opt_lo, opt_hi = soil_spec.ph_optimal
            if soil_ph < tol_lo or soil_ph > tol_hi:
                record(ConstraintEvaluation(
                    constraint_name="soil_ph",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=(
                        f"Soil pH {soil_ph:.2f} is outside tolerable biological range "
                        f"({tol_lo:.1f}-{tol_hi:.1f}) for {crop.crop_name}."
                    ),
                    observed_value=soil_ph,
                    threshold=[tol_lo, tol_hi],
                    unit=CanonicalUnit.PH.value,
                    source=soil_spec.source,
                ))
            elif opt_lo <= soil_ph <= opt_hi:
                record(ConstraintEvaluation(
                    constraint_name="soil_ph",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="PASS",
                    reason=f"Soil pH {soil_ph:.2f} is within optimal range ({opt_lo:.1f}-{opt_hi:.1f}).",
                    observed_value=soil_ph,
                    threshold=[opt_lo, opt_hi],
                    unit=CanonicalUnit.PH.value,
                    source=soil_spec.source,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="soil_ph",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Soil pH {soil_ph:.2f} is outside optimal ({opt_lo:.1f}-{opt_hi:.1f}) "
                        f"but within tolerable bounds ({tol_lo:.1f}-{tol_hi:.1f}). {soil_spec.acidity_management_note}"
                    ),
                    observed_value=soil_ph,
                    threshold=[opt_lo, opt_hi],
                    unit=CanonicalUnit.PH.value,
                    source=soil_spec.source,
                ))

        # 5. Drainage compatibility
        drainage = context.get("drainage")
        if drainage is None:
            record_unknown("drainage", f"Field drainage class unknown; {crop.crop_name} prefers {soil_spec.drainage_preference}.")
        else:
            core_checks_observed += 1
            if soil_spec.drainage_preference == "WELL_DRAINED" and drainage in ("WATERLOGGED", "POOR"):
                if crop.crop_id == "ginger" or drainage == "WATERLOGGED":
                    record(ConstraintEvaluation(
                        constraint_name="soil_drainage",
                        category=ConstraintCategory.HARD_CONSTRAINT,
                        outcome="FAIL",
                        reason=(
                            f"{crop.crop_name} requires WELL_DRAINED soil and cannot tolerate '{drainage}' conditions "
                            "(severe root/rhizome rot risk)."
                        ),
                        observed_value=drainage,
                        threshold=soil_spec.drainage_preference,
                        source=soil_spec.source,
                    ))
                else:
                    record(ConstraintEvaluation(
                        constraint_name="soil_drainage",
                        category=ConstraintCategory.SOFT_PREFERENCE,
                        outcome="CONDITIONAL",
                        reason=f"Drainage '{drainage}' is suboptimal for {crop.crop_name}; raised beds/drainage channels required.",
                        observed_value=drainage,
                        threshold=soil_spec.drainage_preference,
                        source=soil_spec.source,
                    ))
            elif soil_spec.drainage_preference == "MODERATE" and drainage == "WATERLOGGED":
                record(ConstraintEvaluation(
                    constraint_name="soil_drainage",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=f"{crop.crop_name} cannot tolerate standing '{drainage}' conditions.",
                    observed_value=drainage,
                    threshold=soil_spec.drainage_preference,
                    source=soil_spec.source,
                ))
            elif soil_spec.drainage_preference == "WELL_DRAINED" and drainage == "MODERATE":
                record(ConstraintEvaluation(
                    constraint_name="soil_drainage",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=f"Moderate drainage for {crop.crop_name}; ensure surface runoff channels during heavy monsoon.",
                    observed_value=drainage,
                    threshold=soil_spec.drainage_preference,
                    source=soil_spec.source,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="soil_drainage",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="PASS",
                    reason=f"Soil drainage '{drainage}' aligns with {crop.crop_name} ({soil_spec.drainage_preference}).",
                    observed_value=drainage,
                    threshold=soil_spec.drainage_preference,
                    source=soil_spec.source,
                ))

        # 6. Minimum viable area vs Recommended area vs Farmer preference
        verified_min_viable = (
            min_viable_area_override_ha
            if min_viable_area_override_ha is not None
            else (
                req.min_viable_area_ha.value
                if req.min_viable_area_ha.is_available
                else None
            )
        )
        recommended_area = (
            req.recommended_min_area_ha.value
            if req.recommended_min_area_ha.is_available
            else None
        )
        if area_ha is not None:
            if verified_min_viable is not None and area_ha < verified_min_viable:
                record(ConstraintEvaluation(
                    constraint_name="min_viable_area_ha",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="FAIL",
                    reason=(
                        f"Available land ({area_ha:.3f} ha) is below verified minimum viable area "
                        f"({verified_min_viable:.3f} ha) for {crop.crop_name}."
                    ),
                    observed_value=area_ha,
                    threshold=verified_min_viable,
                    unit=CanonicalUnit.HECTARE.value,
                    source="Verified Operational / Agronomic Minimum",
                ))
            elif farm.land.farmer_min_viable_area_ha is not None and area_ha < farm.land.farmer_min_viable_area_ha:
                record(ConstraintEvaluation(
                    constraint_name="farmer_min_viable_area_ha",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="FAIL",
                    reason=(
                        f"Available land ({area_ha:.3f} ha) is below farmer minimum required plot size "
                        f"({farm.land.farmer_min_viable_area_ha:.3f} ha)."
                    ),
                    observed_value=area_ha,
                    threshold=farm.land.farmer_min_viable_area_ha,
                    unit=CanonicalUnit.HECTARE.value,
                    source="Farmer Land Preference",
                ))
            elif recommended_area is not None and area_ha < recommended_area:
                record(ConstraintEvaluation(
                    constraint_name="recommended_plot_area_ha",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Available land ({area_ha:.3f} ha) is smaller than typical commercial field-plot recommendation "
                        f"({recommended_area:.3f} ha); feasible for homestead/micro-plot scale, not biologically infeasible."
                    ),
                    observed_value=area_ha,
                    threshold=recommended_area,
                    unit=CanonicalUnit.HECTARE.value,
                    source=req.recommended_min_area_ha.source,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="land_availability_ha",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="PASS",
                    reason=f"Available land ({area_ha:.3f} ha) satisfies plot scale guidelines.",
                    observed_value=area_ha,
                    threshold=verified_min_viable or recommended_area,
                    unit=CanonicalUnit.HECTARE.value,
                    source="LandAvailability",
                ))

        # 7. Irrigation capability & Separated Water Balance (Demand vs Effective Rainfall vs Net Irrigation Need vs Supply)
        resolved_irrig = context.get("irrigation_available")
        if resolved_irrig is None:
            record_unknown(
                "irrigation_available",
                f"Farm irrigation capability is unknown (essential={water_spec.irrigation_essential} for {crop.crop_name}).",
            )
        else:
            if context.get("drainage") is None:
                core_checks_observed += 1
            if water_spec.irrigation_essential and not resolved_irrig:
                record(ConstraintEvaluation(
                    constraint_name="irrigation_essential",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=(
                        f"{crop.crop_name} requires assured irrigation per KAU PoP, "
                        "but farm plot has no irrigation (rainfed only)."
                    ),
                    observed_value=False,
                    threshold=True,
                    source="KAU Package of Practices",
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="irrigation_essential",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="PASS",
                    reason=f"Irrigation capability ({resolved_irrig}) meets {crop.crop_name} baseline requirement.",
                    observed_value=resolved_irrig,
                    threshold=water_spec.irrigation_essential,
                    source="KAU Package of Practices",
                ))

        # Construct transparent WaterBalanceBreakdown
        if water_spec.total_crop_water_demand_m3_per_ha.is_available:
            demand_obs = water_spec.total_crop_water_demand_m3_per_ha
            demand_val: Optional[float] = demand_obs.value
            demand_basis = "verified crop water demand"
        elif water_spec.min_total_water_m3_per_ha is not None:
            demand_obs = water_spec.min_water_range_observation or missing_observation(
                unit=CanonicalUnit.CUBIC_METRE_PER_HA,
                missing_status=MissingDataStatus.UNVERIFIED_IN_LITERATURE,
            )
            demand_val = water_spec.min_total_water_m3_per_ha
            demand_basis = "documented KAU minimum crop water demand lower bound"
        else:
            demand_obs = water_spec.total_crop_water_demand_m3_per_ha
            demand_val = None
            demand_basis = "unverified"

        eff_rain_obs = farm.water.effective_rainfall_m3_per_ha
        # Derive effective rainfall ONLY when farmer/seasonal source provides it; never treat seasonal total as 100% effective or None as 0
        soil_moist_obs = farm.water.soil_moisture_contribution_m3_per_ha

        if demand_val is not None and eff_rain_obs.is_available and eff_rain_obs.value is not None:
            sm_val = soil_moist_obs.value if (soil_moist_obs.is_available and soil_moist_obs.value is not None) else 0.0
            net_irrig_val = round(max(0.0, demand_val - eff_rain_obs.value - sm_val), 2)
            conv_note = (
                f"net_irrigation = max(0, {demand_val:.1f} [{demand_basis}] - "
                f"{eff_rain_obs.value:.1f} [effective rainfall]"
                + (f" - {sm_val:.1f} [soil moisture]" if soil_moist_obs.is_available else " (soil moisture not provided/0 offset)")
                + ")"
            )
            net_irrig_obs = ProvenanceObservation[float](
                value=net_irrig_val,
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                source="Derived Water Balance (Crop Demand - Effective Rainfall - Soil Moisture)",
                region=f"{context['district']}, {context['state']}",
                applicable_season=season,
                data_quality=DataQuality.ESTIMATED,
                missing_status=MissingDataStatus.AVAILABLE,
                conversion_method=conv_note,
                notes=conv_note,
            )
        else:
            gap_parts = []
            if demand_val is None:
                gap_parts.append("total_crop_water_demand_m3_per_ha")
            if not eff_rain_obs.is_available:
                gap_parts.append("effective_rainfall_m3_per_ha")
            net_irrig_obs = missing_observation(
                unit=CanonicalUnit.CUBIC_METRE_PER_HA,
                missing_status=MissingDataStatus.NOT_PROVIDED if demand_val is not None else MissingDataStatus.UNVERIFIED_IN_LITERATURE,
                notes=(
                    f"Cannot compute actual irrigation requirement because {' and '.join(gap_parts)} "
                    "is unavailable. Total crop water demand is NOT assumed equal to irrigation requirement."
                ),
            )

        water_balance = WaterBalanceBreakdown(
            total_crop_water_demand_m3_per_ha=demand_obs,
            effective_rainfall_m3_per_ha=eff_rain_obs,
            soil_moisture_contribution_m3_per_ha=soil_moist_obs,
            actual_irrigation_requirement_m3_per_ha=net_irrig_obs,
            available_irrigation_water_m3=farm.water.available_water_m3,
            gross_zero_rain_upper_bound_m3_per_ha=demand_val,
            calculation_notes=net_irrig_obs.notes,
        )

        # Evaluate volumetric irrigation feasibility cleanly
        if demand_val is None and water_budget_configured:
            record_unknown(
                "total_crop_water_demand_m3_per_ha",
                f"Volumetric water budget is configured, but total crop water demand (m3/ha) is unverified for {crop.crop_name}; not assumed zero.",
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                source=water_spec.total_crop_water_demand_m3_per_ha.source,
            )
        elif demand_val is None:
            missing_inputs.append("total_crop_water_demand_m3_per_ha")

        if not eff_rain_obs.is_available and water_budget_configured:
            record_unknown(
                "effective_rainfall_m3_per_ha",
                "Volumetric water budget is configured, but effective seasonal rainfall (m3/ha) is unavailable; net irrigation requirement cannot be derived.",
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
            )
        elif not eff_rain_obs.is_available:
            missing_inputs.append("effective_rainfall_m3_per_ha")

        if water_supply_unit_error is not None:
            record_unknown(
                "available_irrigation_water_m3",
                f"Incompatible water supply unit '{farm.water.available_water_m3.unit}': {water_supply_unit_error}",
                unit=farm.water.available_water_m3.unit,
            )
        elif water_scope_error is not None:
            err_name, err_reason, err_unit = water_scope_error
            record_unknown(err_name, err_reason, unit=err_unit)
        elif avail_irrig_water_m3 is None and avail_irrig_per_ha_m3 is None and water_budget_configured:
            record_unknown(
                "available_irrigation_water_m3",
                "Volumetric water budget is enabled, but farm available irrigation water volume (m3 or m3/ha) is missing.",
                unit=farm.water.available_water_m3.unit or CanonicalUnit.CUBIC_METRE.value,
            )

        hard_min_area_for_res = verified_min_viable or farm.land.farmer_min_viable_area_ha
        if net_irrig_obs.is_available and net_irrig_obs.value == 0.0:
            record(ConstraintEvaluation(
                constraint_name="actual_irrigation_water_balance",
                category=ConstraintCategory.RESOURCE_LIMIT,
                outcome="PASS",
                reason="Effective rainfall and soil moisture fully satisfy crop water demand (0 m3/ha net irrigation required).",
                observed_value=avail_irrig_water_m3 if avail_irrig_water_m3 is not None else (avail_irrig_per_ha_m3 or 0.0),
                threshold=0.0,
                unit=CanonicalUnit.CUBIC_METRE_PER_HA.value if avail_irrig_per_ha_m3 is not None else CanonicalUnit.CUBIC_METRE.value,
                source=net_irrig_obs.source,
            ))
        elif net_irrig_obs.is_available and net_irrig_obs.value is not None and net_irrig_obs.value > 0 and avail_irrig_per_ha_m3 is not None:
            net_req = net_irrig_obs.value
            if avail_irrig_per_ha_m3 <= 0:
                record(ConstraintEvaluation(
                    constraint_name="actual_irrigation_water_balance",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="FAIL",
                    reason=(
                        f"Per-hectare irrigation supply ({avail_irrig_per_ha_m3:.1f} m3/ha) is non-positive "
                        f"and cannot meet crop net irrigation requirement ({net_req:.1f} m3/ha)."
                    ),
                    observed_value=avail_irrig_per_ha_m3,
                    threshold=round(net_req, 2),
                    unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                    source=net_irrig_obs.source,
                ))
            elif avail_irrig_per_ha_m3 < net_req:
                if farm.water.water_area_scope == ObservationAreaScope.PER_CULTIVATED_HA:
                    # Portfolio-dependent cap: sum(x_i * net_req_i) <= cap * sum(x_i).
                    # Crop exceeds the average cap individually, so it cannot pass standalone,
                    # but may participate in a blended portfolio with lower-water companion crops.
                    record(ConstraintEvaluation(
                        constraint_name="actual_irrigation_water_balance",
                        category=ConstraintCategory.RESOURCE_LIMIT,
                        outcome="CONDITIONAL",
                        reason=(
                            f"Portfolio-dependent eligibility: crop net irrigation requirement ({net_req:.1f} m3/ha) "
                            f"exceeds per-cultivated-hectare water cap ({avail_irrig_per_ha_m3:.1f} m3/ha) individually "
                            "and can only participate if companion lower-water crops compensate in a multi-crop portfolio."
                        ),
                        observed_value=avail_irrig_per_ha_m3,
                        threshold=round(net_req, 2),
                        unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                        source=net_irrig_obs.source,
                    ))
                    portfolio_dependent_constraints.append("actual_irrigation_water_balance")
                else:
                    record(ConstraintEvaluation(
                        constraint_name="actual_irrigation_water_balance",
                        category=ConstraintCategory.RESOURCE_LIMIT,
                        outcome="FAIL",
                        reason=(
                            f"Per-hectare irrigation supply ({avail_irrig_per_ha_m3:.1f} m3/ha) is below crop "
                            f"net irrigation requirement ({net_req:.1f} m3/ha)."
                        ),
                        observed_value=avail_irrig_per_ha_m3,
                        threshold=round(net_req, 2),
                        unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                        source=net_irrig_obs.source,
                    ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="actual_irrigation_water_balance",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="PASS",
                    reason=(
                        f"Per-hectare irrigation supply ({avail_irrig_per_ha_m3:.1f} m3/ha) satisfies "
                        f"net irrigation requirement ({net_req:.1f} m3/ha)."
                    ),
                    observed_value=avail_irrig_per_ha_m3,
                    threshold=round(net_req, 2),
                    unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                    source=net_irrig_obs.source,
                ))
        elif net_irrig_obs.is_available and net_irrig_obs.value is not None and net_irrig_obs.value > 0 and avail_irrig_water_m3 is not None:
            net_req = net_irrig_obs.value
            max_irrig_area = round(avail_irrig_water_m3 / net_req, 4)
            if avail_irrig_water_m3 <= 0 or (hard_min_area_for_res is not None and avail_irrig_water_m3 < hard_min_area_for_res * net_req):
                min_water_req = (hard_min_area_for_res * net_req) if hard_min_area_for_res else net_req
                record(ConstraintEvaluation(
                    constraint_name="actual_irrigation_water_balance",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="FAIL",
                    reason=(
                        f"Available farm irrigation water ({avail_irrig_water_m3:.1f} m3{water_pool_basis_note}) cannot meet minimum "
                        f"net irrigation requirement ({net_req:.1f} m3/ha; min needed {min_water_req:.1f} m3)."
                    ),
                    observed_value=avail_irrig_water_m3,
                    threshold=round(min_water_req, 2),
                    unit=CanonicalUnit.CUBIC_METRE.value,
                    source=net_irrig_obs.source,
                ))
            elif area_ha is not None and avail_irrig_water_m3 < area_ha * net_req:
                if feasible_max_area is not None:
                    feasible_max_area = min(feasible_max_area, max_irrig_area)
                record(ConstraintEvaluation(
                    constraint_name="actual_irrigation_water_balance",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Available irrigation water ({avail_irrig_water_m3:.1f} m3{water_pool_basis_note}) covers net irrigation for up to "
                        f"{max_irrig_area:.2f} ha ({net_req:.1f} m3/ha after effective rainfall), below full {area_ha:.2f} ha."
                    ),
                    observed_value=avail_irrig_water_m3,
                    threshold=round(area_ha * net_req, 2),
                    unit=CanonicalUnit.CUBIC_METRE.value,
                    source=net_irrig_obs.source,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="actual_irrigation_water_balance",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="PASS",
                    reason=(
                        f"Available irrigation water ({avail_irrig_water_m3:.1f} m3{water_pool_basis_note}) covers full net irrigation "
                        f"requirement ({round((area_ha or 1.0) * net_req, 1)} m3)."
                    ),
                    observed_value=avail_irrig_water_m3,
                    threshold=round((area_ha or 1.0) * net_req, 2),
                    unit=CanonicalUnit.CUBIC_METRE.value,
                    source=net_irrig_obs.source,
                ))
        elif net_irrig_obs.is_available and net_irrig_obs.value is not None and net_irrig_obs.value > 0 and resolved_irrig is False:
            record(ConstraintEvaluation(
                constraint_name="actual_irrigation_water_balance",
                category=ConstraintCategory.RESOURCE_LIMIT,
                outcome="CONDITIONAL",
                reason=(
                    f"Rainfed plot has an unmet net irrigation requirement of {net_irrig_obs.value:.1f} m3/ha "
                    "beyond effective rainfall and soil moisture; supplemental irrigation or drought tolerance is needed."
                ),
                observed_value=0.0,
                threshold=round((area_ha or 1.0) * net_irrig_obs.value, 2),
                unit=CanonicalUnit.CUBIC_METRE.value,
                source=net_irrig_obs.source,
            ))
        elif demand_val is not None and not eff_rain_obs.is_available and (avail_irrig_water_m3 is not None or avail_irrig_per_ha_m3 is not None):
            # Never reject based on unadjusted gross crop demand when effective rainfall is unknown
            if avail_irrig_per_ha_m3 is not None:
                record(ConstraintEvaluation(
                    constraint_name="actual_irrigation_water_balance",
                    category=ConstraintCategory.MISSING_EVIDENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Effective rainfall is unknown so net irrigation requirement is unverified; per-ha supply "
                        f"({avail_irrig_per_ha_m3:.1f} m3/ha) vs gross demand ({demand_val:.0f} m3/ha) depends on seasonal rainfall."
                    ),
                    observed_value=avail_irrig_per_ha_m3,
                    unit=CanonicalUnit.CUBIC_METRE_PER_HA.value,
                    source=demand_obs.source,
                ))
            else:
                max_zero_rain_area = round(avail_irrig_water_m3 / demand_val, 4) if demand_val > 0 else None
                record(ConstraintEvaluation(
                    constraint_name="actual_irrigation_water_balance",
                    category=ConstraintCategory.MISSING_EVIDENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Effective rainfall is unknown so net irrigation requirement is unverified; even under a zero-rain "
                        f"gross upper bound ({demand_val:.0f} m3/ha), {avail_irrig_water_m3:.1f} m3 would supply {max_zero_rain_area:.2f} ha, "
                        "and actual feasibility depends on seasonal rainfall."
                    ),
                    observed_value=avail_irrig_water_m3,
                    unit=CanonicalUnit.CUBIC_METRE.value,
                    source=demand_obs.source,
                ))

        # 8. Climate feasibility — separate growing-period evidence vs snapshot current weather
        has_seasonal_temp = seasonal_climate is not None and seasonal_climate.temperature_c is not None
        has_seasonal_rain = seasonal_climate is not None and seasonal_climate.rainfall_mm is not None

        if has_seasonal_temp:
            core_checks_observed += 1
            t_val = seasonal_climate.temperature_c
            t_tol_lo, t_tol_hi = req.temp_tolerable_c
            t_opt_lo, t_opt_hi = req.temp_optimal_c
            scope_lbl = seasonal_climate.scope.value
            if t_val < t_tol_lo or t_val > t_tol_hi:
                record(ConstraintEvaluation(
                    constraint_name="seasonal_temperature_c",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=(
                        f"{scope_lbl} temperature {t_val:.1f}°C is outside crop tolerable growing-period range "
                        f"({t_tol_lo:.0f}-{t_tol_hi:.0f}°C) for {crop.crop_name}."
                    ),
                    observed_value=t_val,
                    threshold=[t_tol_lo, t_tol_hi],
                    unit=CanonicalUnit.CELSIUS.value,
                    source=seasonal_climate.source or scope_lbl,
                ))
            elif t_opt_lo <= t_val <= t_opt_hi:
                record(ConstraintEvaluation(
                    constraint_name="seasonal_temperature_c",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="PASS",
                    reason=f"{scope_lbl} temperature {t_val:.1f}°C matches optimal band ({t_opt_lo:.0f}-{t_opt_hi:.0f}°C).",
                    observed_value=t_val,
                    threshold=[t_opt_lo, t_opt_hi],
                    unit=CanonicalUnit.CELSIUS.value,
                    source=seasonal_climate.source or scope_lbl,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="seasonal_temperature_c",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"{scope_lbl} temperature {t_val:.1f}°C is outside optimal ({t_opt_lo:.0f}-{t_opt_hi:.0f}°C) "
                        f"but within tolerable limits ({t_tol_lo:.0f}-{t_tol_hi:.0f}°C)."
                    ),
                    observed_value=t_val,
                    threshold=[t_opt_lo, t_opt_hi],
                    unit=CanonicalUnit.CELSIUS.value,
                    source=seasonal_climate.source or scope_lbl,
                ))
        else:
            record_unknown(
                "seasonal_climate_temperature_c",
                "Seasonal climate normal or crop-cycle temperature forecast is unavailable.",
                unit=CanonicalUnit.CELSIUS.value,
            )
            if snapshot_climate is not None and snapshot_climate.temperature_c is not None:
                core_checks_observed += 1
                s_temp = snapshot_climate.temperature_c
                t_tol_lo, t_tol_hi = req.temp_tolerable_c
                if s_temp < t_tol_lo or s_temp > t_tol_hi:
                    record(ConstraintEvaluation(
                        constraint_name="current_weather_temperature_c",
                        category=ConstraintCategory.SOFT_PREFERENCE,
                        outcome="CONDITIONAL",
                        reason=(
                            f"Current weather reading ({s_temp:.1f}°C) is outside crop tolerable limits ({t_tol_lo:.0f}-{t_tol_hi:.0f}°C), "
                            "but a single snapshot reading does not reject a full growing season; check seasonal normals."
                        ),
                        observed_value=s_temp,
                        threshold=[t_tol_lo, t_tol_hi],
                        unit=CanonicalUnit.CELSIUS.value,
                        source=snapshot_climate.source or snapshot_climate.scope.value,
                    ))

        if has_seasonal_rain:
            core_checks_observed += 1
            r_val = seasonal_climate.rainfall_mm
            r_tol_lo, r_tol_hi = water_spec.rainfall_tolerable_mm
            r_opt_lo, r_opt_hi = water_spec.rainfall_optimal_mm
            scope_lbl = seasonal_climate.scope.value
            if r_val < r_tol_lo and resolved_irrig is False:
                record(ConstraintEvaluation(
                    constraint_name="seasonal_rainfall_mm",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=(
                        f"Rainfed {scope_lbl} rainfall ({r_val:.0f} mm) is below tolerable crop minimum "
                        f"({r_tol_lo:.0f} mm) without irrigation for {crop.crop_name}."
                    ),
                    observed_value=r_val,
                    threshold=r_tol_lo,
                    unit=CanonicalUnit.MILLIMETRES.value,
                    source=seasonal_climate.source or scope_lbl,
                ))
            elif r_val > r_tol_hi and soil_spec.drainage_preference == "WELL_DRAINED":
                record(ConstraintEvaluation(
                    constraint_name="seasonal_rainfall_mm",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Heavy {scope_lbl} rainfall ({r_val:.0f} mm) exceeds upper tolerable ({r_tol_hi:.0f} mm); "
                        "strict surface drainage required."
                    ),
                    observed_value=r_val,
                    threshold=[r_opt_lo, r_opt_hi],
                    unit=CanonicalUnit.MILLIMETRES.value,
                    source=seasonal_climate.source or scope_lbl,
                ))
            elif r_val < r_opt_lo or r_val > r_opt_hi:
                record(ConstraintEvaluation(
                    constraint_name="seasonal_rainfall_mm",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=f"{scope_lbl} rainfall ({r_val:.0f} mm) is outside optimal ({r_opt_lo:.0f}-{r_opt_hi:.0f} mm); moisture management advised.",
                    observed_value=r_val,
                    threshold=[r_opt_lo, r_opt_hi],
                    unit=CanonicalUnit.MILLIMETRES.value,
                    source=seasonal_climate.source or scope_lbl,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="seasonal_rainfall_mm",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="PASS",
                    reason=f"{scope_lbl} rainfall ({r_val:.0f} mm) matches optimal band ({r_opt_lo:.0f}-{r_opt_hi:.0f} mm).",
                    observed_value=r_val,
                    threshold=[r_opt_lo, r_opt_hi],
                    unit=CanonicalUnit.MILLIMETRES.value,
                    source=seasonal_climate.source or scope_lbl,
                ))
        else:
            record_unknown(
                "seasonal_climate_rainfall_mm",
                "Seasonal rainfall normal or crop-cycle rainfall forecast is unavailable.",
                unit=CanonicalUnit.MILLIMETRES.value,
            )
            if snapshot_climate is not None and snapshot_climate.rainfall_mm is not None:
                core_checks_observed += 1
                s_rain = snapshot_climate.rainfall_mm
                r_tol_lo, r_tol_hi = water_spec.rainfall_tolerable_mm
                if s_rain < r_tol_lo or s_rain > r_tol_hi:
                    record(ConstraintEvaluation(
                        constraint_name="current_weather_rainfall_mm",
                        category=ConstraintCategory.SOFT_PREFERENCE,
                        outcome="CONDITIONAL",
                        reason=(
                            f"Current/short-period rainfall observation ({s_rain:.0f} mm) differs from full-cycle bounds "
                            f"({r_tol_lo:.0f}-{r_tol_hi:.0f} mm); seasonal totals determine actual rainfed adequacy."
                        ),
                        observed_value=s_rain,
                        threshold=[r_tol_lo, r_tol_hi],
                        unit=CanonicalUnit.MILLIMETRES.value,
                        source=snapshot_climate.source or snapshot_climate.scope.value,
                    ))

        # 9. Cultivation duration constraint (days)
        if not req.duration_days.is_available and duration_configured:
            record_unknown(
                "crop_duration_days",
                f"Duration constraint ({farm.max_duration_days} days) is configured, but standardized crop duration is unavailable for {crop.crop_name}.",
                unit=CanonicalUnit.DAYS.value,
                source=req.duration_days.source,
            )
        elif not req.duration_days.is_available:
            missing_inputs.append("crop_duration_days")
        if farm.max_duration_days is not None:
            if req.duration_days_min is None:
                record(ConstraintEvaluation(
                    constraint_name="cultivation_duration_days",
                    category=ConstraintCategory.MISSING_EVIDENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Farmer time window ({farm.max_duration_days} days) cannot be verified because "
                        f"{crop.crop_name} lacks a standardized cycle duration."
                    ),
                    observed_value=farm.max_duration_days,
                    unit=CanonicalUnit.DAYS.value,
                    source=req.duration_days.source,
                ))
            elif req.duration_days_min > farm.max_duration_days:
                record(ConstraintEvaluation(
                    constraint_name="cultivation_duration_days",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=(
                        f"Minimum crop cycle ({req.duration_days_min} days) exceeds farmer available window "
                        f"({farm.max_duration_days} days)."
                    ),
                    observed_value=farm.max_duration_days,
                    threshold=req.duration_days_min,
                    unit=CanonicalUnit.DAYS.value,
                    source=req.duration_days.source,
                ))
            elif req.duration_days_max is not None and req.duration_days_max > farm.max_duration_days:
                record(ConstraintEvaluation(
                    constraint_name="cultivation_duration_days",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Only short-duration varieties ({req.duration_days_min}-{farm.max_duration_days} days) fit within "
                        f"the {farm.max_duration_days}-day window (long-duration up to {req.duration_days_max} days)."
                    ),
                    observed_value=farm.max_duration_days,
                    threshold=[req.duration_days_min, req.duration_days_max],
                    unit=CanonicalUnit.DAYS.value,
                    source=req.duration_days.source,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="cultivation_duration_days",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="PASS",
                    reason=(
                        f"Crop duration ({req.duration_days_min}-{req.duration_days_max} days) fits within "
                        f"{farm.max_duration_days} days."
                    ),
                    observed_value=farm.max_duration_days,
                    threshold=req.duration_days_max or req.duration_days_min,
                    unit=CanonicalUnit.DAYS.value,
                    source=req.duration_days.source,
                ))

        # 10. Budget vs verified cultivation cost (INR) — evaluated when budget constraint is configured;
        # NEVER forces unconfigured optional budget on FEASIBLE, and NEVER treats missing cost/budget as 0 when configured.
        resolved_cost_per_ha = cost_per_ha_inr
        cost_source_label = "Farmer / Caller Provided Cost" if cost_per_ha_inr is not None else None
        if budget_configured and resolved_cost_per_ha is None and db is not None:
            cost_res = self.cost_service.estimate_cost(
                crop_name=crop.crop_name,
                state=context["state"],
                district=context["district"],
                area_ha=area_ha or 1.0,
                allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
                db=db,
            )
            prov = cost_res.get("data_provenance", {})
            has_db_verified = (
                prov.get("farmer_provided_categories", 0) > 0
                or prov.get("official_benchmark_categories", 0) > 0
            )
            has_opted_est = allow_scale_of_finance_estimates and prov.get("estimated_categories", 0) > 0
            cost_val = cost_res.get("total_cost_per_hectare_inr")
            if (has_db_verified or has_opted_est) and cost_val and float(cost_val) > 0:
                resolved_cost_per_ha = float(cost_val)
                cost_source_label = f"CultivationCostService ({cost_res.get('status')})"

        budget_mode: Optional[str] = None
        total_budget_inr: Optional[float] = None
        per_cultivated_ha_budget_inr: Optional[float] = None
        budget_basis_note: str = ""

        if budget_configured:
            budget_obs = farm.budget.available_budget_inr if farm.budget is not None else None
            b_scope = farm.budget.budget_area_scope if farm.budget is not None else ObservationAreaScope.UNSPECIFIED
            if (
                budget_obs is None
                or not budget_obs.is_available
                or budget_obs.value is None
                or not math.isfinite(float(budget_obs.value))
                or float(budget_obs.value) < 0
            ):
                record_unknown(
                    "available_budget_inr",
                    "Budget constraint is enabled, but available working-capital budget is missing or invalid.",
                    unit=(budget_obs.unit if budget_obs is not None else CanonicalUnit.INR.value),
                )
            else:
                b_val = float(budget_obs.value)
                b_unit = (budget_obs.unit or CanonicalUnit.INR.value).strip().lower().replace("₹", "inr").replace("rs", "inr")
                if b_unit in ("inr", "total", "inr/total"):
                    if b_scope in (
                        ObservationAreaScope.PER_TOTAL_FARM_HA,
                        ObservationAreaScope.PER_CULTIVATED_HA,
                    ):
                        record_unknown(
                            "budget_area_scope",
                            f"Budget unit '{budget_obs.unit}' (total farm INR) conflicts with declared budget_area_scope '{b_scope.value}'.",
                            unit=budget_obs.unit,
                        )
                    else:
                        budget_mode = "total"
                        total_budget_inr = round(b_val, 2)
                elif b_unit in ("inr/ha", "inr/hectare"):
                    if b_scope == ObservationAreaScope.PER_TOTAL_FARM_HA:
                        # Scope equation (matches M4 allocation.py):
                        # Total available budget (INR) = budget rate (INR/ha) * total farm area (ha)
                        if area_ha is None or float(area_ha) <= 0:
                            record_unknown(
                                "total_available_ha",
                                "Per-total-farm-hectare budget (INR/ha) requires verified total farm area (ha).",
                                unit=CanonicalUnit.HECTARE.value,
                            )
                        else:
                            budget_mode = "total"
                            total_budget_inr = round(b_val * float(area_ha), 2)
                            budget_basis_note = (
                                f" (derived from ₹{b_val:,.2f}/ha × {float(area_ha):.4f} ha total farm)"
                            )
                    elif b_scope == ObservationAreaScope.PER_CULTIVATED_HA:
                        # Scope equation (matches M3 ranking.py & M4 allocation.py):
                        # For cultivated area x > 0: x * cost_per_ha <= x * budget_rate <==> cost_per_ha <= budget_rate.
                        # Never multiply per-cultivated-ha budget by total farm area.
                        budget_mode = "per_cultivated_ha"
                        per_cultivated_ha_budget_inr = round(b_val, 2)
                    else:
                        record_unknown(
                            "budget_area_scope",
                            (
                                f"Per-hectare budget unit '{budget_obs.unit}' lacks explicit area denominator scope "
                                "(expected PER_TOTAL_FARM_HA or PER_CULTIVATED_HA); refusing to assume farm area."
                            ),
                            unit=CanonicalUnit.INR_PER_HA.value,
                        )
                else:
                    record_unknown(
                        "available_budget_inr_unit",
                        f"Incompatible farm budget unit '{budget_obs.unit}' (expected INR or INR/ha).",
                        unit=budget_obs.unit or "unknown",
                    )

            if resolved_cost_per_ha is None:
                record_unknown(
                    "cultivation_cost_per_ha_inr",
                    f"Budget constraint is enabled, but verified per-hectare cultivation cost is unavailable for {crop.crop_name}; not assumed to be ₹0.",
                    unit=CanonicalUnit.INR_PER_HA.value,
                )
        else:
            if resolved_cost_per_ha is None:
                missing_inputs.append("cultivation_cost_per_ha_inr")

        if budget_configured and resolved_cost_per_ha is not None and resolved_cost_per_ha > 0:
            if budget_mode == "total" and total_budget_inr is not None:
                max_budget_area = round(total_budget_inr / resolved_cost_per_ha, 4)
                min_budget_req = (hard_min_area_for_res * resolved_cost_per_ha) if hard_min_area_for_res else None
                if total_budget_inr <= 0 or (min_budget_req is not None and total_budget_inr < min_budget_req):
                    threshold_amt = min_budget_req if min_budget_req is not None else resolved_cost_per_ha
                    record(ConstraintEvaluation(
                        constraint_name="budget_inr",
                        category=ConstraintCategory.RESOURCE_LIMIT,
                        outcome="FAIL",
                        reason=(
                            f"Available budget (₹{total_budget_inr:,.2f}{budget_basis_note}) cannot fund viable cultivation "
                            f"(minimum required ₹{threshold_amt:,.2f} at ₹{resolved_cost_per_ha:,.2f}/ha)."
                        ),
                        observed_value=total_budget_inr,
                        threshold=round(threshold_amt, 2),
                        unit=CanonicalUnit.INR.value,
                        source=cost_source_label,
                    ))
                elif area_ha is not None and total_budget_inr < area_ha * resolved_cost_per_ha:
                    if feasible_max_area is not None:
                        feasible_max_area = min(feasible_max_area, max_budget_area)
                    record(ConstraintEvaluation(
                        constraint_name="budget_inr",
                        category=ConstraintCategory.RESOURCE_LIMIT,
                        outcome="CONDITIONAL",
                        reason=(
                            f"Available budget (₹{total_budget_inr:,.2f}{budget_basis_note}) supports up to {max_budget_area:.2f} ha "
                            f"of {crop.crop_name}, less than full land area ({area_ha:.2f} ha)."
                        ),
                        observed_value=total_budget_inr,
                        threshold=round(area_ha * resolved_cost_per_ha, 2),
                        unit=CanonicalUnit.INR.value,
                        source=cost_source_label,
                    ))
                else:
                    record(ConstraintEvaluation(
                        constraint_name="budget_inr",
                        category=ConstraintCategory.RESOURCE_LIMIT,
                        outcome="PASS",
                        reason=f"Budget (₹{total_budget_inr:,.2f}{budget_basis_note}) covers full cultivation cost.",
                        observed_value=total_budget_inr,
                        threshold=round((area_ha or 1.0) * resolved_cost_per_ha, 2),
                        unit=CanonicalUnit.INR.value,
                        source=cost_source_label,
                    ))
            elif budget_mode == "per_cultivated_ha" and per_cultivated_ha_budget_inr is not None:
                if per_cultivated_ha_budget_inr <= 0:
                    record(ConstraintEvaluation(
                        constraint_name="budget_inr",
                        category=ConstraintCategory.RESOURCE_LIMIT,
                        outcome="FAIL",
                        reason=(
                            f"Per-cultivated-hectare budget allowance (₹{per_cultivated_ha_budget_inr:,.2f}/ha) is non-positive "
                            f"and cannot fund crop cultivation cost (₹{resolved_cost_per_ha:,.2f}/ha)."
                        ),
                        observed_value=per_cultivated_ha_budget_inr,
                        threshold=round(resolved_cost_per_ha, 2),
                        unit=CanonicalUnit.INR_PER_HA.value,
                        source=cost_source_label,
                    ))
                elif resolved_cost_per_ha > per_cultivated_ha_budget_inr:
                    # Portfolio-dependent cap: sum(x_i * cost_i) <= budget_rate * sum(x_i).
                    # Crop exceeds the average cap individually (cannot pass standalone),
                    # but may participate in a blended portfolio with lower-cost companion crops.
                    record(ConstraintEvaluation(
                        constraint_name="budget_inr",
                        category=ConstraintCategory.RESOURCE_LIMIT,
                        outcome="CONDITIONAL",
                        reason=(
                            f"Portfolio-dependent eligibility: crop cultivation cost (₹{resolved_cost_per_ha:,.2f}/ha) "
                            f"exceeds per-cultivated-hectare budget cap (₹{per_cultivated_ha_budget_inr:,.2f}/ha) individually "
                            "and can only participate if companion lower-cost crops compensate in a multi-crop portfolio."
                        ),
                        observed_value=per_cultivated_ha_budget_inr,
                        threshold=round(resolved_cost_per_ha, 2),
                        unit=CanonicalUnit.INR_PER_HA.value,
                        source=cost_source_label,
                    ))
                    portfolio_dependent_constraints.append("budget_inr")
                else:
                    record(ConstraintEvaluation(
                        constraint_name="budget_inr",
                        category=ConstraintCategory.RESOURCE_LIMIT,
                        outcome="PASS",
                        reason=(
                            f"Per-cultivated-hectare budget allowance (₹{per_cultivated_ha_budget_inr:,.2f}/ha) covers "
                            f"crop cultivation cost (₹{resolved_cost_per_ha:,.2f}/ha)."
                        ),
                        observed_value=per_cultivated_ha_budget_inr,
                        threshold=round(resolved_cost_per_ha, 2),
                        unit=CanonicalUnit.INR_PER_HA.value,
                        source=cost_source_label,
                    ))

        # 11. Determine final deterministic feasibility status
        # Core agronomic + climate checks are always material; resource/budget/duration checks are
        # material when configured/relevant, while unconfigured optional constraints never force missing-data penalties.
        material_unknown_names = {
            "growing_season",
            "soil_type",
            "soil_ph",
            "drainage",
            "irrigation_available",
            "seasonal_climate_temperature_c",
            "seasonal_climate_rainfall_mm",
        }
        if water_budget_configured:
            material_unknown_names.update({
                "total_crop_water_demand_m3_per_ha",
                "effective_rainfall_m3_per_ha",
                "available_irrigation_water_m3",
                "water_area_scope",
                "total_available_ha",
            })
        if duration_configured:
            material_unknown_names.add("crop_duration_days")
        if budget_configured:
            material_unknown_names.update({
                "available_budget_inr",
                "available_budget_inr_unit",
                "budget_area_scope",
                "total_available_ha",
                "cultivation_cost_per_ha_inr",
            })

        active_material_unknowns = [
            u for u in unknowns if u.constraint_name in material_unknown_names
        ]

        dedup_missing = list(dict.fromkeys(missing_inputs))
        if hard_failures:
            status = FeasibilityStatus.INFEASIBLE
            feasible_max_area = 0.0
            reasons = [f.reason for f in hard_failures]
        elif core_checks_observed < self.MIN_REQUIRED_AGRONOMIC_CHECKS:
            status = FeasibilityStatus.INSUFFICIENT_DATA
            reasons = [
                f"Insufficient agronomic evidence ({core_checks_observed}/{self.MIN_REQUIRED_AGRONOMIC_CHECKS} "
                "core field parameters observed). Provide soil, season, irrigation/drainage, or climate details."
            ]
        elif conditionals or active_material_unknowns:
            status = FeasibilityStatus.CONDITIONALLY_FEASIBLE
            reasons = [c.reason for c in conditionals] + [u.reason for u in active_material_unknowns]
        else:
            status = FeasibilityStatus.FEASIBLE
            reasons = [p.reason for p in passed] or [f"{crop.crop_name} satisfies all evaluated material constraints."]

        return CropFeasibilityResult(
            crop_id=crop.crop_id,
            crop_name=crop.crop_name,
            status=status,
            region_verification="VERIFIED",
            region=region_label,
            feasible_max_area_ha=round(feasible_max_area, 4) if feasible_max_area is not None else None,
            water_balance=water_balance,
            hard_failures=hard_failures,
            conditional_requirements=conditionals,
            passed_constraints=passed,
            unknown_constraints=unknowns,
            configured_constraints=configured_constraints,
            optional_unconfigured_constraints=optional_unconfigured,
            missing_inputs=dedup_missing,
            reasons=reasons,
            suitability_score=suit_res.get("suitability_score"),
            suitability_grade=suit_res.get("suitability_grade"),
            evidence_confidence=suit_res.get("confidence_level", "INSUFFICIENT"),
            data_provenance={
                "environmental_context_provenance": context.get("provenance", {}),
                "evidence_sources": suit_res.get("evidence_sources", []),
                "crop_catalog_citations": list(crop.agronomic_requirements.source_citations),
                "portfolio_dependent_constraints": list(dict.fromkeys(portfolio_dependent_constraints)),
                "water_supply_normalization": water_supply_norm_meta,
            },
            engine_version=self.ENGINE_VERSION,
        )

    def evaluate_all_crops(
        self,
        *,
        farm: FarmProfileSpec,
        crops: Optional[List[str]] = None,
        costs_per_ha_inr: Optional[Dict[str, float]] = None,
        allow_scale_of_finance_estimates: bool = False,
        db: Optional[Session] = None,
    ) -> List[CropFeasibilityResult]:
        """Evaluates feasibility across requested crops or all catalog crops."""
        target_crops = crops or [c.crop_name for c in self.data_service.list_supported_crops()]
        cost_map = {k.strip().lower(): v for k, v in (costs_per_ha_inr or {}).items()}
        return [
            self.evaluate_crop(
                crop_name=name,
                farm=farm,
                cost_per_ha_inr=cost_map.get(name.strip().lower()),
                allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
                db=db,
            )
            for name in target_crops
        ]


crop_feasibility_engine = CropFeasibilityEngine()
