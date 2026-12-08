"""Regional Crop Yield Estimation Service (Phase 3).

Calculates expected yield separately from crop suitability scores using:
    Expected Yield = Regional Baseline Yield × Evidence-Based Adjustment Factors

Baseline priority:
1. Verified database district CropCost yield benchmark (converted quintals/acre -> tonnes/ha) when populated.
2. Official DES Kerala / KAU Package of Practices / ICAR documented productivity ranges.

Strictly refuses to invent missing baselines (e.g. unknown crops or Coconut nut-count-only metrics
without verified nut-weight conversions) and downgrades confidence when evidence is sparse.
"""

import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.intelligence.forecasting.yield_forecaster import yield_forecaster
from app.services.agricultural_data_service import (
    AgriculturalDataService,
    CropAgronomicProfile,
    agricultural_data_service,
)
from app.services.crop_suitability_service import CropSuitabilityService, crop_suitability_service

logger = logging.getLogger(__name__)

# 1 quintal (100 kg) = 0.1 tonnes; 1 hectare = 2.4710538147 acres => 0.2471053815 t/ha per quintal/acre
QUINTAL_PER_ACRE_TO_TONNES_PER_HA = 0.24710538


def _linear_multiplier(score: float, min_mult: float, max_mult: float) -> float:
    """Maps an observed 0-100 factor score linearly to a conservative yield multiplier."""
    clamped = max(0.0, min(100.0, float(score)))
    return round(min_mult + (max_mult - min_mult) * (clamped / 100.0), 4)


# Transparent bounds for evidence-based adjustments: (min_multiplier_at_0, max_multiplier_at_100)
ADJUSTMENT_BOUNDS: Dict[str, Tuple[float, float]] = {
    "soil_type": (0.82, 1.00),
    "soil_ph": (0.80, 1.00),
    "nutrients": (0.85, 1.05),
    "water_availability": (0.70, 1.05),
    "rainfall": (0.80, 1.00),
    "temperature": (0.80, 1.00),
    "season": (0.78, 1.00),
}


class YieldEstimationService:
    """Computes transparent baseline-and-adjustment crop yield estimates in tonnes/hectare."""

    def __init__(
        self,
        data_service: Optional[AgriculturalDataService] = None,
        suitability_service: Optional[CropSuitabilityService] = None,
    ):
        self.data_service = data_service or agricultural_data_service
        self.suitability_service = suitability_service or crop_suitability_service

    def estimate_crop_yield(
        self,
        crop_name: str,
        *,
        db: Optional[Session] = None,
        **env_kwargs: Any,
    ) -> Dict[str, Any]:
        """Estimates crop yield range (tonnes/ha) and total production (tonnes) with provenance."""
        context = self.data_service.resolve_environmental_context(db=db, **env_kwargs)
        profile: Optional[CropAgronomicProfile] = self.data_service.get_crop_profile(crop_name)

        if profile is None:
            return {
                "crop_name": crop_name,
                "crop_id": crop_name.strip().lower().replace(" ", "_"),
                "state": context["state"],
                "district": context["district"],
                "status": "insufficient_data",
                "suitability_score": None,
                "baseline_yield_per_ha": None,
                "expected_yield_range": None,
                "yield_unit": "tonnes/hectare",
                "total_expected_production": None,
                "total_production_unit": "tonnes",
                "cultivation_area_ha": context.get("area_ha"),
                "adjustment_factors": [],
                "combined_adjustment_multiplier": None,
                "confidence_level": "INSUFFICIENT",
                "evidence_sources": [],
                "missing_inputs": ["documented_crop_baseline"],
                "limiting_factors": [f"No verified Kerala/Palakkad regional yield statistics found for '{crop_name}'."],
                "soil_provenance": context.get("soil_resolution"),
                "explanation": f"Cannot estimate yield for '{crop_name}' without verified regional productivity benchmarks.",
                "disclaimer": "Evidence-based agronomic estimate, not a guaranteed harvest outcome.",
            }

        suitability = self.suitability_service.evaluate_crop(profile.crop_name, context=context, db=db)
        db_bench = self.data_service.get_db_yield_and_suitability_benchmarks(
            db, profile.crop_name, context["state"], context["district"]
        )

        # Resolve baseline yield in tonnes/hectare
        baseline_min: Optional[float] = profile.baseline_yield_min_t_ha
        baseline_point: Optional[float] = profile.baseline_yield_point_t_ha
        baseline_max: Optional[float] = profile.baseline_yield_max_t_ha
        baseline_source_type = "OFFICIAL_REGIONAL_LITERATURE"
        evidence_sources = list(suitability["evidence_sources"])

        cost_row = db_bench.get("cost_row")
        if cost_row is not None and cost_row.expected_yield_quintals_per_acre and float(cost_row.expected_yield_quintals_per_acre) > 0:
            db_t_ha = round(float(cost_row.expected_yield_quintals_per_acre) * QUINTAL_PER_ACRE_TO_TONNES_PER_HA, 2)
            baseline_point = db_t_ha
            if baseline_min is None:
                baseline_min = round(db_t_ha * 0.85, 2)
            if baseline_max is None:
                baseline_max = round(db_t_ha * 1.15, 2)
            baseline_source_type = "DATABASE_CROP_COST_BENCHMARK"
            evidence_sources.append({
                "source_id": "crop_costs_db",
                "name": cost_row.source_reference or "Database CropCost Expected Yield",
                "url": "",
            })

        # Handle crops without a standardized tonnes/ha regional baseline (e.g., Coconut reported in nuts/ha)
        if baseline_point is None or baseline_min is None or baseline_max is None:
            return {
                "crop_name": profile.crop_name,
                "crop_id": profile.crop_id,
                "state": context["state"],
                "district": context["district"],
                "status": "insufficient_yield_unit_data",
                "suitability_score": suitability["suitability_score"],
                "baseline_yield_per_ha": None,
                "expected_yield_range": None,
                "yield_unit": "tonnes/hectare",
                "total_expected_production": None,
                "total_production_unit": "tonnes",
                "cultivation_area_ha": context.get("area_ha"),
                "adjustment_factors": [],
                "combined_adjustment_multiplier": None,
                "confidence_level": "LOW",
                "evidence_sources": evidence_sources,
                "missing_inputs": list(dict.fromkeys(suitability["missing_inputs"] + ["standardized_tonnes_per_ha_baseline"])),
                "limiting_factors": list(suitability["negative_factors"]) + [profile.yield_notes],
                "soil_provenance": context.get("soil_resolution"),
                "explanation": (
                    f"{profile.crop_name} suitability is {suitability['suitability_score']}/100, "
                    f"but regional tonnes/hectare yield is not generated directly: {profile.yield_notes}"
                ),
                "disclaimer": "Evidence-based agronomic estimate, not a guaranteed harvest outcome.",
            }

        # Compute transparent evidence-based adjustment factors from observed suitability components
        adjustment_factors: List[Dict[str, Any]] = []
        limiting_factors: List[str] = list(suitability["negative_factors"])
        combined_mult = 1.0
        observed_adj_count = 0

        for factor_key, bounds in ADJUSTMENT_BOUNDS.items():
            f_data = suitability["factor_scores"].get(factor_key, {})
            is_missing = bool(f_data.get("is_missing", True))
            f_score = float(f_data.get("score", 40.0))

            if is_missing:
                mult = 1.0
                reason = "Input missing; no speculative adjustment applied (neutral 1.00x)."
            else:
                observed_adj_count += 1
                mult = _linear_multiplier(f_score, bounds[0], bounds[1])
                reason = f_data.get("notes", "")
                if mult < 0.95 and reason and reason not in limiting_factors:
                    limiting_factors.append(reason)

            combined_mult *= mult
            adjustment_factors.append({
                "factor": factor_key,
                "multiplier": mult,
                "is_observed": not is_missing,
                "factor_score": f_score if not is_missing else None,
                "reason": reason,
            })

        clamped_mult = round(max(0.45, min(1.12, combined_mult)), 4)

        exp_low = round(baseline_min * clamped_mult, 2)
        exp_point = round(baseline_point * clamped_mult, 2)
        exp_high = round(baseline_max * clamped_mult, 2)

        area_ha = context.get("area_ha")
        total_prod: Optional[Dict[str, float]] = None
        if area_ha is not None and area_ha > 0:
            total_prod = {
                "min": round(exp_low * area_ha, 2),
                "expected": round(exp_point * area_ha, 2),
                "max": round(exp_high * area_ha, 2),
            }

        # Optional supervised ML yield prediction (only used if strictly validated > baseline)
        ml_yield_pred: Dict[str, Any] = {
            "status": "UNAVAILABLE",
            "reason": "Database session not provided.",
            "model_name": None,
            "predicted_yield_t_ha": None,
        }
        yield_model_status = "DETERMINISTIC_BASELINE_FALLBACK"
        if db is not None:
            ml_yield_pred = yield_forecaster.predict_crop_yield(
                db,
                crop_name=profile.crop_name,
                district=context["district"],
                season=context.get("season"),
                area_ha=area_ha,
            )
            if ml_yield_pred.get("status") == "ML_VALIDATED" and ml_yield_pred.get("predicted_yield_t_ha") is not None:
                yield_model_status = "ML_VALIDATED"
                exp_point = float(ml_yield_pred["predicted_yield_t_ha"])
                interval = ml_yield_pred.get("prediction_interval")
                if interval:
                    exp_low = float(interval["min"])
                    exp_high = float(interval["max"])
                if area_ha is not None and area_ha > 0:
                    total_prod = {
                        "min": round(exp_low * area_ha, 2),
                        "expected": round(exp_point * area_ha, 2),
                        "max": round(exp_high * area_ha, 2),
                    }
                evidence_sources.append({
                    "source_id": "ml_yield_forecaster",
                    "name": f"Supervised Yield Model ({ml_yield_pred.get('model_version')})",
                    "url": "",
                })

        # Yield confidence accounts for BOTH input evidence availability AND baseline data sufficiency
        suit_conf = suitability["confidence_level"]
        if profile.yield_data_sufficiency == "PARTIAL":
            confidence = "MEDIUM" if suit_conf == "HIGH" else ("LOW" if suit_conf in ("LOW", "INSUFFICIENT") else "LOW")
        elif baseline_source_type == "OFFICIAL_REGIONAL_LITERATURE" and observed_adj_count == 0:
            confidence = "LOW"
        else:
            confidence = suit_conf

        explanation = (
            f"Regional baseline for {profile.crop_name} in {context['district']}, {context['state']} "
            f"is {baseline_point:.2f} t/ha (range {baseline_min:.2f}-{baseline_max:.2f} t/ha; {baseline_source_type}). "
            f"Applying {observed_adj_count}/7 observed agronomic adjustment factors gives a combined multiplier of {clamped_mult:.3f}x, "
            f"yielding {exp_point:.2f} t/ha (range {exp_low:.2f}-{exp_high:.2f} t/ha) with {confidence} confidence."
        )
        if area_ha is None:
            explanation += " Cultivation area was not provided, so total farm production in tonnes is omitted."

        return {
            "crop_name": profile.crop_name,
            "crop_id": profile.crop_id,
            "state": context["state"],
            "district": context["district"],
            "status": "estimated",
            "suitability_score": suitability["suitability_score"],
            "baseline_yield_per_ha": {
                "min": round(baseline_min, 2),
                "point": round(baseline_point, 2),
                "max": round(baseline_max, 2),
                "source_type": baseline_source_type,
                "sufficiency": profile.yield_data_sufficiency,
                "notes": profile.yield_notes,
            },
            "expected_yield_range": {
                "min": exp_low,
                "expected": exp_point,
                "max": exp_high,
            },
            "yield_unit": "tonnes/hectare",
            "total_expected_production": total_prod,
            "total_production_unit": "tonnes",
            "cultivation_area_ha": round(area_ha, 4) if area_ha is not None else None,
            "adjustment_factors": adjustment_factors,
            "combined_adjustment_multiplier": clamped_mult,
            "confidence_level": confidence,
            "yield_model_status": yield_model_status,
            "ml_yield_prediction": ml_yield_pred,
            "evidence_sources": evidence_sources,
            "missing_inputs": suitability["missing_inputs"],
            "limiting_factors": limiting_factors,
            "soil_provenance": context.get("soil_resolution"),
            "explanation": explanation,
            "disclaimer": "Evidence-based agronomic estimate, not a guaranteed harvest outcome.",
        }


yield_estimation_service = YieldEstimationService()

