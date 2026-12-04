"""Deterministic Crop Feasibility Engine (Milestone 2).

Evaluates hard agronomic/resource constraints separately from soft suitability
preferences and missing data, reusing AgriculturalDataService, CropSuitabilityService,
and CultivationCostService without duplicating their logic.
"""

from decimal import Decimal
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.intelligence.decision.catalog_adapter import CropCatalogAdapter, crop_catalog_adapter
from app.intelligence.decision.models import (
    ConstraintCategory,
    ConstraintEvaluation,
    Crop,
    CropFeasibilityResult,
    FarmProfileSpec,
    FeasibilityStatus,
)
from app.intelligence.decision.units import CanonicalUnit
from app.services.agricultural_data_service import AgriculturalDataService, agricultural_data_service
from app.services.crop_suitability_service import CropSuitabilityService, crop_suitability_service
from app.services.cultivation_cost_service import CultivationCostService, cultivation_cost_service


class CropFeasibilityEngine:
    """Deterministic constraint evaluator returning FEASIBLE / CONDITIONALLY_FEASIBLE / INFEASIBLE / INSUFFICIENT_DATA."""

    ENGINE_VERSION = "feasibility-v1.0"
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

    def evaluate_crop(
        self,
        *,
        crop_name: str,
        farm: FarmProfileSpec,
        cost_per_ha_inr: Optional[float] = None,
        min_area_override_ha: Optional[float] = None,
        allow_scale_of_finance_estimates: bool = False,
        db: Optional[Session] = None,
    ) -> CropFeasibilityResult:
        """Evaluates hard constraints, conditional preferences, resource bounds, and evidence gaps for one crop."""
        crop: Optional[Crop] = self.catalog_adapter.to_canonical_crop(
            crop_name,
            state=farm.state,
            district=farm.district,
        )
        if crop is None:
            return CropFeasibilityResult(
                crop_id=crop_name.strip().lower().replace(" ", "_"),
                crop_name=crop_name,
                status=FeasibilityStatus.INSUFFICIENT_DATA,
                feasible_max_area_ha=None,
                missing_inputs=["documented_crop_profile"],
                reasons=[f"No verified agronomic profile exists for '{crop_name}' in the crop catalog."],
                evidence_confidence="INSUFFICIENT",
                engine_version=self.ENGINE_VERSION,
            )

        area_ha = farm.land.total_available_ha.value
        irrig_avail = farm.water.irrigation_available.value
        avail_water_m3 = farm.water.available_water_m3.value
        avail_budget_inr = farm.budget.available_budget_inr.value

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
            rainfall_mm=farm.rainfall_mm,
            temperature_c=farm.temperature_c,
            humidity_pct=farm.humidity_pct,
            area_ha=area_ha,
            farmer_profile_id=farm.farmer_profile_id,
            use_regional_soil_estimate=farm.use_regional_soil_estimate,
            db=db,
        )
        suit_res = self.suitability_service.evaluate_crop(crop.crop_name, context=context, db=db)

        req = crop.agronomic_requirements
        soil_spec = req.soil_suitability
        water_spec = req.water_requirement

        hard_failures: List[ConstraintEvaluation] = []
        conditionals: List[ConstraintEvaluation] = []
        passed: List[ConstraintEvaluation] = []
        missing_inputs: List[str] = list(suit_res.get("missing_inputs", []))
        core_checks_observed = 0
        feasible_max_area: Optional[float] = area_ha

        def record(ev: ConstraintEvaluation) -> None:
            if ev.outcome == "FAIL":
                hard_failures.append(ev)
            elif ev.outcome == "CONDITIONAL":
                conditionals.append(ev)
            elif ev.outcome == "PASS":
                passed.append(ev)

        # 1. Regional applicability
        db_bench = self.data_service.get_db_yield_and_suitability_benchmarks(
            db, crop.crop_name, context["state"], context["district"]
        )
        region_verified = self.catalog_adapter.is_region_verified(context["state"]) or bool(
            db_bench.get("suitability_rows")
        )
        if not region_verified:
            missing_inputs.append("regional_crop_validation")
            record(ConstraintEvaluation(
                constraint_name="regional_applicability",
                category=ConstraintCategory.SOFT_PREFERENCE,
                outcome="CONDITIONAL",
                reason=(
                    f"Agronomic catalog thresholds are verified for Kerala; '{context['state']}' "
                    "lacks verified local suitability records in database."
                ),
                observed_value=f"{context['district']}, {context['state']}",
                threshold="Kerala or DB regional CropSuitability",
                source="CropCatalogAdapter",
            ))
        else:
            record(ConstraintEvaluation(
                constraint_name="regional_applicability",
                category=ConstraintCategory.HARD_CONSTRAINT,
                outcome="PASS",
                reason=f"Verified regional agronomic data applies to {context['state']}.",
                observed_value=context["state"],
                source="KAU / DES Kerala",
            ))

        # 2. Growing season & planting window
        season = context.get("season")
        if season is not None:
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

        # 3. Soil type compatibility (hard outside preferred + tolerable; soft on tolerable)
        soil_type = context.get("soil_type")
        if soil_type is not None:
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

        # 4. Soil pH compatibility (missing pH must NEVER reject)
        soil_ph = context.get("soil_ph")
        if soil_ph is not None:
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
        if drainage is not None:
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

        # 6. Irrigation requirement & Volumetric water constraint (m3)
        resolved_irrig = context.get("irrigation_available")
        if resolved_irrig is not None:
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
                    reason=(
                        f"Irrigation availability ({resolved_irrig}) satisfies {crop.crop_name} requirement."
                    ),
                    observed_value=resolved_irrig,
                    threshold=water_spec.irrigation_essential,
                    source="KAU Package of Practices",
                ))

        # Volumetric water check ONLY when crop volumetric requirement is verified AND farm water budget provided
        min_area = min_area_override_ha if min_area_override_ha is not None else req.min_recommended_area_ha
        crop_water_per_ha = (
            water_spec.water_requirement_m3_per_ha.value
            if water_spec.water_requirement_m3_per_ha.is_available
            else water_spec.min_water_m3_per_ha
        )
        if crop_water_per_ha is None:
            missing_inputs.append("crop_water_m3_per_ha")
        if avail_water_m3 is None:
            missing_inputs.append("available_water_m3")

        if crop_water_per_ha is not None and avail_water_m3 is not None:
            water_basis = (
                "verified point demand"
                if water_spec.water_requirement_m3_per_ha.is_available
                else "minimum documented KAU lower bound"
            )
            min_required_water = min_area * crop_water_per_ha
            max_water_area = round(avail_water_m3 / crop_water_per_ha, 4) if crop_water_per_ha > 0 else None
            if avail_water_m3 < min_required_water:
                record(ConstraintEvaluation(
                    constraint_name="volumetric_water_budget",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="FAIL",
                    reason=(
                        f"Available water ({avail_water_m3:.1f} m3) is below minimum viable plot requirement "
                        f"({min_required_water:.1f} m3 for {min_area:.2f} ha using {water_basis} "
                        f"{crop_water_per_ha:.0f} m3/ha)."
                    ),
                    observed_value=avail_water_m3,
                    threshold=round(min_required_water, 2),
                    unit=CanonicalUnit.CUBIC_METRE.value,
                    source=water_spec.water_requirement_m3_per_ha.source or "KAU Package of Practices",
                ))
            elif area_ha is not None and avail_water_m3 < area_ha * crop_water_per_ha:
                if max_water_area is not None and feasible_max_area is not None:
                    feasible_max_area = min(feasible_max_area, max_water_area)
                record(ConstraintEvaluation(
                    constraint_name="volumetric_water_budget",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Available water ({avail_water_m3:.1f} m3) covers up to {max_water_area:.2f} ha of "
                        f"{crop.crop_name} (based on {water_basis} {crop_water_per_ha:.0f} m3/ha), below total "
                        f"land {area_ha:.2f} ha."
                    ),
                    observed_value=avail_water_m3,
                    threshold=round(area_ha * crop_water_per_ha, 2),
                    unit=CanonicalUnit.CUBIC_METRE.value,
                    source=water_spec.water_requirement_m3_per_ha.source or "KAU Package of Practices",
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="volumetric_water_budget",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="PASS",
                    reason=f"Available water ({avail_water_m3:.1f} m3) is sufficient using {water_basis}.",
                    observed_value=avail_water_m3,
                    threshold=round((area_ha or min_area) * crop_water_per_ha, 2),
                    unit=CanonicalUnit.CUBIC_METRE.value,
                    source=water_spec.water_requirement_m3_per_ha.source or "KAU Package of Practices",
                ))

        # 7. Temperature & Rainfall climate checks
        temp = context.get("temperature_c")
        if temp is not None:
            core_checks_observed += 1
            t_tol_lo, t_tol_hi = req.temp_tolerable_c
            t_opt_lo, t_opt_hi = req.temp_optimal_c
            if temp < t_tol_lo or temp > t_tol_hi:
                record(ConstraintEvaluation(
                    constraint_name="temperature_c",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=f"Temperature {temp:.1f}°C is outside tolerable range ({t_tol_lo:.0f}-{t_tol_hi:.0f}°C).",
                    observed_value=temp,
                    threshold=[t_tol_lo, t_tol_hi],
                    unit=CanonicalUnit.CELSIUS.value,
                    source="KAU / IMD Normals",
                ))
            elif t_opt_lo <= temp <= t_opt_hi:
                record(ConstraintEvaluation(
                    constraint_name="temperature_c",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="PASS",
                    reason=f"Temperature {temp:.1f}°C fits optimal band ({t_opt_lo:.0f}-{t_opt_hi:.0f}°C).",
                    observed_value=temp,
                    threshold=[t_opt_lo, t_opt_hi],
                    unit=CanonicalUnit.CELSIUS.value,
                    source="KAU / IMD Normals",
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="temperature_c",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Temperature {temp:.1f}°C is outside optimal ({t_opt_lo:.0f}-{t_opt_hi:.0f}°C) "
                        f"but within tolerable limits ({t_tol_lo:.0f}-{t_tol_hi:.0f}°C); thermal/mulching care advised."
                    ),
                    observed_value=temp,
                    threshold=[t_opt_lo, t_opt_hi],
                    unit=CanonicalUnit.CELSIUS.value,
                    source="KAU / IMD Normals",
                ))

        rainfall = context.get("rainfall_mm")
        if rainfall is not None:
            core_checks_observed += 1
            r_tol_lo, r_tol_hi = water_spec.rainfall_tolerable_mm
            r_opt_lo, r_opt_hi = water_spec.rainfall_optimal_mm
            if rainfall < r_tol_lo and resolved_irrig is False:
                record(ConstraintEvaluation(
                    constraint_name="rainfall_mm",
                    category=ConstraintCategory.HARD_CONSTRAINT,
                    outcome="FAIL",
                    reason=(
                        f"Rainfed rainfall ({rainfall:.0f} mm) is below tolerable minimum ({r_tol_lo:.0f} mm) "
                        f"without irrigation for {crop.crop_name}."
                    ),
                    observed_value=rainfall,
                    threshold=r_tol_lo,
                    unit=CanonicalUnit.MILLIMETRES.value,
                    source="KAU / IMD",
                ))
            elif rainfall > r_tol_hi and soil_spec.drainage_preference == "WELL_DRAINED":
                record(ConstraintEvaluation(
                    constraint_name="rainfall_mm",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Heavy rainfall ({rainfall:.0f} mm) exceeds {crop.crop_name} tolerable upper limit "
                        f"({r_tol_hi:.0f} mm); strict surface drainage required."
                    ),
                    observed_value=rainfall,
                    threshold=[r_opt_lo, r_opt_hi],
                    unit=CanonicalUnit.MILLIMETRES.value,
                    source="KAU / IMD",
                ))
            elif rainfall < r_opt_lo or rainfall > r_opt_hi:
                record(ConstraintEvaluation(
                    constraint_name="rainfall_mm",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="CONDITIONAL",
                    reason=f"Rainfall ({rainfall:.0f} mm) is outside optimal ({r_opt_lo:.0f}-{r_opt_hi:.0f} mm); moisture management advised.",
                    observed_value=rainfall,
                    threshold=[r_opt_lo, r_opt_hi],
                    unit=CanonicalUnit.MILLIMETRES.value,
                    source="KAU / IMD",
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="rainfall_mm",
                    category=ConstraintCategory.SOFT_PREFERENCE,
                    outcome="PASS",
                    reason=f"Rainfall ({rainfall:.0f} mm) matches optimal band ({r_opt_lo:.0f}-{r_opt_hi:.0f} mm).",
                    observed_value=rainfall,
                    threshold=[r_opt_lo, r_opt_hi],
                    unit=CanonicalUnit.MILLIMETRES.value,
                    source="KAU / IMD",
                ))

        # 8. Cultivation duration constraint (days)
        if not req.duration_days.is_available:
            missing_inputs.append("crop_duration_days")
        if farm.max_duration_days is not None:
            if req.duration_days_min is None:
                record(ConstraintEvaluation(
                    constraint_name="cultivation_duration_days",
                    category=ConstraintCategory.MISSING_EVIDENCE,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Farmer time window ({farm.max_duration_days} days) cannot be strictly verified because "
                        f"{crop.crop_name} lacks a single standardized cycle duration."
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

        # 9. Land availability (hectares)
        if area_ha is not None:
            if area_ha < min_area:
                record(ConstraintEvaluation(
                    constraint_name="land_availability_ha",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="FAIL",
                    reason=(
                        f"Available land ({area_ha:.3f} ha) is below minimum recommended plot size "
                        f"({min_area:.3f} ha) for {crop.crop_name}."
                    ),
                    observed_value=area_ha,
                    threshold=min_area,
                    unit=CanonicalUnit.HECTARE.value,
                    source="KAU Agronomic Guidelines",
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="land_availability_ha",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="PASS",
                    reason=f"Available land ({area_ha:.3f} ha) meets minimum viable area ({min_area:.3f} ha).",
                    observed_value=area_ha,
                    threshold=min_area,
                    unit=CanonicalUnit.HECTARE.value,
                    source="KAU Agronomic Guidelines",
                ))

        # 10. Budget vs verified cultivation cost (INR) — NEVER fabricate or treat missing cost as 0
        resolved_cost_per_ha = cost_per_ha_inr
        cost_source_label = "Farmer / Caller Provided Cost" if cost_per_ha_inr is not None else None
        if resolved_cost_per_ha is None and db is not None:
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

        if avail_budget_inr is None:
            missing_inputs.append("available_budget_inr")
        if resolved_cost_per_ha is None:
            missing_inputs.append("cultivation_cost_per_ha_inr")

        if avail_budget_inr is not None and resolved_cost_per_ha is not None and resolved_cost_per_ha > 0:
            min_budget = min_area * resolved_cost_per_ha
            max_budget_area = round(avail_budget_inr / resolved_cost_per_ha, 4)
            if avail_budget_inr < min_budget:
                record(ConstraintEvaluation(
                    constraint_name="budget_inr",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="FAIL",
                    reason=(
                        f"Available budget (₹{avail_budget_inr:,.2f}) is insufficient for minimum plot area "
                        f"({min_area:.2f} ha × ₹{resolved_cost_per_ha:,.2f}/ha = ₹{min_budget:,.2f})."
                    ),
                    observed_value=avail_budget_inr,
                    threshold=round(min_budget, 2),
                    unit=CanonicalUnit.INR.value,
                    source=cost_source_label,
                ))
            elif area_ha is not None and avail_budget_inr < area_ha * resolved_cost_per_ha:
                if feasible_max_area is not None:
                    feasible_max_area = min(feasible_max_area, max_budget_area)
                record(ConstraintEvaluation(
                    constraint_name="budget_inr",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="CONDITIONAL",
                    reason=(
                        f"Available budget (₹{avail_budget_inr:,.2f}) supports up to {max_budget_area:.2f} ha "
                        f"of {crop.crop_name}, less than full land area ({area_ha:.2f} ha)."
                    ),
                    observed_value=avail_budget_inr,
                    threshold=round(area_ha * resolved_cost_per_ha, 2),
                    unit=CanonicalUnit.INR.value,
                    source=cost_source_label,
                ))
            else:
                record(ConstraintEvaluation(
                    constraint_name="budget_inr",
                    category=ConstraintCategory.RESOURCE_LIMIT,
                    outcome="PASS",
                    reason=f"Budget (₹{avail_budget_inr:,.2f}) covers full cultivation cost.",
                    observed_value=avail_budget_inr,
                    threshold=round((area_ha or min_area) * resolved_cost_per_ha, 2),
                    unit=CanonicalUnit.INR.value,
                    source=cost_source_label,
                ))

        # Determine final deterministic feasibility status
        dedup_missing = list(dict.fromkeys(missing_inputs))
        if hard_failures:
            status = FeasibilityStatus.INFEASIBLE
            feasible_max_area = 0.0
            reasons = [f.reason for f in hard_failures]
        elif core_checks_observed < self.MIN_REQUIRED_AGRONOMIC_CHECKS:
            status = FeasibilityStatus.INSUFFICIENT_DATA
            reasons = [
                f"Insufficient agronomic evidence ({core_checks_observed}/{self.MIN_REQUIRED_AGRONOMIC_CHECKS} "
                f"core field parameters observed). Provide soil, season, irrigation/drainage, or climate details."
            ]
        elif conditionals:
            status = FeasibilityStatus.CONDITIONALLY_FEASIBLE
            reasons = [c.reason for c in conditionals]
        else:
            status = FeasibilityStatus.FEASIBLE
            reasons = [p.reason for p in passed] or [f"{crop.crop_name} satisfies all evaluated agronomic constraints."]

        return CropFeasibilityResult(
            crop_id=crop.crop_id,
            crop_name=crop.crop_name,
            status=status,
            feasible_max_area_ha=round(feasible_max_area, 4) if feasible_max_area is not None else None,
            hard_failures=hard_failures,
            conditional_requirements=conditionals,
            passed_constraints=passed,
            missing_inputs=dedup_missing,
            reasons=reasons,
            suitability_score=suit_res.get("suitability_score"),
            suitability_grade=suit_res.get("suitability_grade"),
            evidence_confidence=suit_res.get("confidence_level", "INSUFFICIENT"),
            data_provenance={
                "environmental_context_provenance": context.get("provenance", {}),
                "evidence_sources": suit_res.get("evidence_sources", []),
                "crop_catalog_citations": list(crop.agronomic_requirements.source_citations),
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
