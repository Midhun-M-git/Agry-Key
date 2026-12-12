"""Modular Rule-Based Crop Suitability Scoring Engine (Phase 3).

Evaluates 7 normalized agronomic factors (0-100 scale):
1. Soil type compatibility
2. Soil pH compatibility
3. Soil nutrient & organic carbon compatibility (ICAR SHC limits)
4. Water availability & soil drainage compatibility
5. Rainfall suitability
6. Temperature (& humidity stress) suitability
7. Seasonal compatibility

Strictly separates suitability scores (0-100) from regional yield predictions.
Missing inputs never receive a perfect score and reduce confidence explicitly.
"""

from dataclasses import asdict, dataclass
import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.services.agricultural_data_service import (
    AgriculturalDataService,
    CropAgronomicProfile,
    ICAR_SHC_LIMITS,
    agricultural_data_service,
)

logger = logging.getLogger(__name__)

# Conservative score assigned when a factor has zero observed/verified input.
# Ensures missing inputs NEVER inflate suitability toward 100.
MISSING_FACTOR_SCORE = 40.0


@dataclass(frozen=True)
class SuitabilityWeights:
    """Configurable normalized factor weights for suitability scoring."""

    soil_type: float = 0.20
    soil_ph: float = 0.15
    nutrients: float = 0.15
    water_availability: float = 0.20
    rainfall: float = 0.10
    temperature: float = 0.10
    season: float = 0.10

    def normalized(self) -> Dict[str, float]:
        raw = asdict(self)
        for k, v in raw.items():
            if v < 0:
                raise ValueError(f"Suitability weight '{k}' cannot be negative: {v}")
        total = sum(raw.values())
        if total <= 0:
            raise ValueError("Sum of suitability weights must be positive.")
        return {k: round(v / total, 6) for k, v in raw.items()}


def _score_range_linear(
    value: float,
    optimal: Tuple[float, float],
    tolerable: Tuple[float, float],
) -> float:
    """Scores a continuous variable in [0, 100] with smooth linear decay outside optimal bounds."""
    opt_low, opt_high = optimal
    tol_low, tol_high = tolerable

    if opt_low <= value <= opt_high:
        return 100.0
    if value < opt_low:
        if value >= tol_low and opt_low > tol_low:
            ratio = (value - tol_low) / (opt_low - tol_low)
            return round(55.0 + 45.0 * ratio, 1)
        span = max(0.5, (opt_low - tol_low) or 1.0)
        deficit = tol_low - value
        return round(max(10.0, 55.0 - 45.0 * (deficit / span)), 1)

    # value > opt_high
    if value <= tol_high and tol_high > opt_high:
        ratio = (tol_high - value) / (tol_high - opt_high)
        return round(55.0 + 45.0 * ratio, 1)
    span = max(0.5, (tol_high - opt_high) or 1.0)
    excess = value - tol_high
    return round(max(10.0, 55.0 - 45.0 * (excess / span)), 1)


def _score_nutrient_level(value: float, param_key: str, demand: str) -> Tuple[float, str]:
    """Scores a single ICAR SHC soil parameter (N, P, K, or OC) against crop demand."""
    limits = ICAR_SHC_LIMITS[param_key]
    low_lt = limits["low_lt"]
    high_gt = limits["high_gt"]

    if value < low_lt:
        # Low nutrient fertility
        if demand == "HIGH":
            return 45.0, "LOW (insufficient for high-demand crop without supplementation)"
        if demand == "MEDIUM":
            return 60.0, "LOW (moderate supplementation needed)"
        return 75.0, "LOW (tolerable for low-demand crop)"

    if value <= high_gt:
        # Medium fertility
        if demand == "HIGH":
            return 85.0, "MEDIUM"
        return 95.0, "MEDIUM (well balanced)"

    # High fertility
    return 100.0, "HIGH"


class CropSuitabilityService:
    """Computes transparent multi-factor crop suitability assessments."""

    def __init__(
        self,
        data_service: Optional[AgriculturalDataService] = None,
        default_weights: Optional[SuitabilityWeights] = None,
    ):
        self.data_service = data_service or agricultural_data_service
        self.default_weights = default_weights or SuitabilityWeights()

    @staticmethod
    def _classify_suitability(score: float) -> str:
        if score >= 80.0:
            return "HIGHLY_SUITABLE"
        if score >= 65.0:
            return "SUITABLE"
        if score >= 50.0:
            return "MODERATELY_SUITABLE"
        if score >= 35.0:
            return "MARGINAL"
        return "UNSUITABLE"

    @staticmethod
    def _classify_confidence(observed_weight: float, missing_count: int, total_factors: int) -> str:
        if observed_weight >= 0.80 and missing_count <= 2:
            return "HIGH"
        if observed_weight >= 0.50:
            return "MEDIUM"
        if observed_weight >= 0.15 or (total_factors - missing_count) >= 1:
            return "LOW"
        return "INSUFFICIENT"

    def evaluate_crop(
        self,
        crop_name: str,
        context: Dict[str, Any],
        weights: Optional[SuitabilityWeights] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """Evaluates suitability for one crop against resolved agronomic context."""
        profile: Optional[CropAgronomicProfile] = self.data_service.get_crop_profile(crop_name)
        if profile is None:
            return {
                "crop_name": crop_name,
                "crop_id": crop_name.strip().lower().replace(" ", "_"),
                "status": "insufficient_data",
                "suitability_score": 0.0,
                "suitability_grade": "UNSUPPORTED",
                "confidence_level": "INSUFFICIENT",
                "evidence_coverage_pct": 0.0,
                "factor_scores": {},
                "missing_inputs": ["documented_crop_profile"],
                "positive_factors": [],
                "negative_factors": [f"No verified Kerala/Palakkad agronomic profile for '{crop_name}'."],
                "explanation": f"Insufficient documented agricultural data to score '{crop_name}'.",
                "evidence_sources": [],
            }

        norm_weights = (weights or self.default_weights).normalized()
        db_bench = self.data_service.get_db_yield_and_suitability_benchmarks(
            db, profile.crop_name, context["state"], context["district"]
        )

        factor_scores: Dict[str, Dict[str, Any]] = {}
        missing_inputs: List[str] = []
        positive_factors: List[str] = []
        negative_factors: List[str] = []
        observed_weight = 0.0

        # Track granular missing fields cleanly
        for field_name in (
            "soil_type", "soil_ph", "nitrogen_kg_ha", "phosphorus_kg_ha",
            "potassium_kg_ha", "organic_carbon_pct", "drainage",
            "irrigation_available", "rainfall_mm", "temperature_c",
            "humidity_pct", "season", "area_ha",
        ):
            if context.get(field_name) is None:
                missing_inputs.append(field_name)

        # 1. Soil type compatibility
        soil_type = context.get("soil_type")
        if soil_type is None:
            s_score = MISSING_FACTOR_SCORE
            s_notes = "Soil type not provided; assigned conservative neutral baseline (not ideal)."
            factor_scores["soil_type"] = {
                "score": s_score, "weight": norm_weights["soil_type"],
                "is_missing": True, "status": "MISSING", "notes": s_notes,
            }
        else:
            observed_weight += norm_weights["soil_type"]
            if soil_type in profile.preferred_soils:
                s_score = 100.0
                s_notes = f"{soil_type} is a preferred soil type for {profile.crop_name}."
                positive_factors.append(s_notes)
            elif soil_type in profile.tolerable_soils:
                s_score = 72.0
                s_notes = f"{soil_type} is moderately compatible for {profile.crop_name} with soil management."
                positive_factors.append(s_notes)
            else:
                s_score = 30.0
                s_notes = f"{soil_type} is suboptimal for {profile.crop_name} (preferred: {', '.join(profile.preferred_soils[:3])})."
                negative_factors.append(s_notes)
            factor_scores["soil_type"] = {
                "score": s_score, "weight": norm_weights["soil_type"],
                "is_missing": False,
                "status": context["provenance"].get("soil_type", "OBSERVED"),
                "notes": s_notes,
            }

        # 2. Soil pH compatibility
        soil_ph = context.get("soil_ph")
        if soil_ph is None:
            ph_score = MISSING_FACTOR_SCORE
            ph_notes = "Soil pH not provided; KAU recommends testing acidity before planting."
            factor_scores["soil_ph"] = {
                "score": ph_score, "weight": norm_weights["soil_ph"],
                "is_missing": True, "status": "MISSING", "notes": ph_notes,
            }
        else:
            observed_weight += norm_weights["soil_ph"]
            ph_score = _score_range_linear(soil_ph, profile.ph_optimal, profile.ph_tolerable)
            opt_lo, opt_hi = profile.ph_optimal
            if opt_lo <= soil_ph <= opt_hi:
                ph_notes = f"Soil pH {soil_ph:.2f} is within optimal range ({opt_lo}-{opt_hi})."
                positive_factors.append(ph_notes)
            elif soil_ph < opt_lo:
                ph_notes = f"Acidic soil pH {soil_ph:.2f} below optimal {opt_lo}-{opt_hi}. {profile.acidity_management_note}"
                negative_factors.append(ph_notes)
            else:
                ph_notes = f"Alkaline soil pH {soil_ph:.2f} above optimal {opt_lo}-{opt_hi}."
                negative_factors.append(ph_notes)
            factor_scores["soil_ph"] = {
                "score": ph_score, "weight": norm_weights["soil_ph"],
                "is_missing": False,
                "status": context["provenance"].get("soil_ph", "OBSERVED"),
                "notes": ph_notes,
            }

        # 3. Nutrient compatibility (N, P, K, Organic Carbon via ICAR SHC limits)
        nutrient_map = [
            ("nitrogen_kg_ha", "Nitrogen (N)"),
            ("phosphorus_kg_ha", "Phosphorus (P)"),
            ("potassium_kg_ha", "Potassium (K)"),
            ("organic_carbon_pct", "Organic Carbon (OC)"),
        ]
        available_nutrients: List[Tuple[str, float, str]] = []
        for n_key, n_label in nutrient_map:
            n_val = context.get(n_key)
            if n_val is not None:
                sub_score, sub_desc = _score_nutrient_level(n_val, n_key, profile.nutrient_demand)
                available_nutrients.append((n_label, sub_score, sub_desc))

        if not available_nutrients:
            nut_score = MISSING_FACTOR_SCORE
            nut_notes = "No N, P, K, or Organic Carbon test values provided."
            factor_scores["nutrients"] = {
                "score": nut_score, "weight": norm_weights["nutrients"],
                "is_missing": True, "status": "MISSING", "notes": nut_notes,
            }
        else:
            # Partial nutrients scale observed weight proportionally
            frac_avail = len(available_nutrients) / 4.0
            observed_weight += norm_weights["nutrients"] * frac_avail
            # Blend available scores with conservative baseline for missing sub-nutrients so partial N-only cannot score 100
            raw_sum = sum(x[1] for x in available_nutrients) + (4 - len(available_nutrients)) * MISSING_FACTOR_SCORE
            nut_score = round(raw_sum / 4.0, 1)
            details = "; ".join(f"{lbl}: {desc}" for lbl, _, desc in available_nutrients)
            if len(available_nutrients) < 4:
                nut_notes = f"Partial soil test ({len(available_nutrients)}/4 parameters): {details}."
            else:
                nut_notes = f"SHC nutrient status ({profile.nutrient_demand} demand crop): {details}."
            if nut_score >= 75.0:
                positive_factors.append(nut_notes)
            elif nut_score < 60.0:
                negative_factors.append(nut_notes)
            factor_scores["nutrients"] = {
                "score": nut_score, "weight": norm_weights["nutrients"],
                "is_missing": False,
                "status": "PARTIAL" if len(available_nutrients) < 4 else "OBSERVED",
                "notes": nut_notes,
            }

        # 4. Water availability & soil drainage compatibility
        drainage = context.get("drainage")
        irrig = context.get("irrigation_available")
        if drainage is None and irrig is None:
            wat_score = MISSING_FACTOR_SCORE
            wat_notes = "Neither irrigation availability nor soil drainage specified."
            factor_scores["water_availability"] = {
                "score": wat_score, "weight": norm_weights["water_availability"],
                "is_missing": True, "status": "MISSING", "notes": wat_notes,
            }
        else:
            sub_scores: List[float] = []
            notes_parts: List[str] = []
            parts_observed = 0

            if irrig is not None:
                parts_observed += 1
                if irrig:
                    sub_scores.append(100.0)
                    notes_parts.append("Assured irrigation available.")
                else:
                    if profile.irrigation_essential:
                        sub_scores.append(35.0)
                        notes_parts.append(f"{profile.crop_name} strongly benefits from assured irrigation; rainfed only carries moisture stress risk.")
                    elif profile.water_requirement == "LOW":
                        sub_scores.append(85.0)
                        notes_parts.append(f"Rainfed cultivation feasible for low water-demand {profile.crop_name}.")
                    else:
                        sub_scores.append(65.0)
                        notes_parts.append(f"Rainfed possible for {profile.crop_name} if monsoon distribution is favorable.")
            else:
                sub_scores.append(MISSING_FACTOR_SCORE)
                notes_parts.append("Irrigation availability not specified.")

            if drainage is not None:
                parts_observed += 1
                if profile.drainage_preference == "WELL_DRAINED":
                    d_map = {"WELL_DRAINED": 100.0, "GOOD": 100.0, "MODERATE": 70.0, "POOR": 15.0, "WATERLOGGED": 10.0}
                    d_score = d_map.get(drainage, 60.0)
                elif profile.drainage_preference == "SUBMERGENCE_TOLERANT":
                    d_map = {"POOR": 90.0, "WATERLOGGED": 95.0, "MODERATE": 95.0, "WELL_DRAINED": 70.0, "GOOD": 70.0}
                    d_score = d_map.get(drainage, 75.0)
                else:
                    d_map = {"MODERATE": 95.0, "WELL_DRAINED": 90.0, "GOOD": 90.0, "POOR": 40.0, "WATERLOGGED": 20.0}
                    d_score = d_map.get(drainage, 65.0)
                sub_scores.append(d_score)
                notes_parts.append(f"Soil drainage '{drainage}' vs crop preference '{profile.drainage_preference}'.")
            else:
                sub_scores.append(MISSING_FACTOR_SCORE)
                notes_parts.append("Soil drainage class not specified.")

            observed_weight += norm_weights["water_availability"] * (parts_observed / 2.0)
            wat_score = round(sum(sub_scores) / 2.0, 1)
            wat_notes = " ".join(notes_parts)
            if wat_score >= 75.0:
                positive_factors.append(wat_notes)
            elif wat_score < 60.0:
                negative_factors.append(wat_notes)
            factor_scores["water_availability"] = {
                "score": wat_score, "weight": norm_weights["water_availability"],
                "is_missing": False,
                "status": "PARTIAL" if parts_observed < 2 else "OBSERVED",
                "notes": wat_notes,
            }

        # 5. Rainfall suitability
        rainfall = context.get("rainfall_mm")
        if rainfall is None:
            rain_score = MISSING_FACTOR_SCORE
            rain_notes = "Rainfall data not provided for crop cycle."
            factor_scores["rainfall"] = {
                "score": rain_score, "weight": norm_weights["rainfall"],
                "is_missing": True, "status": "MISSING", "notes": rain_notes,
            }
        else:
            observed_weight += norm_weights["rainfall"]
            rain_score = _score_range_linear(rainfall, profile.rainfall_optimal_mm, profile.rainfall_tolerable_mm)
            # If waterlogging sensitive and rainfall exceeds upper tolerable significantly, warn strongly
            if profile.drainage_preference == "WELL_DRAINED" and rainfall > profile.rainfall_tolerable_mm[1]:
                rain_score = max(15.0, rain_score - 15.0)
            r_lo, r_hi = profile.rainfall_optimal_mm
            if rain_score >= 80.0:
                rain_notes = f"Rainfall {rainfall:.0f} mm aligns well with optimal range ({r_lo:.0f}-{r_hi:.0f} mm)."
                positive_factors.append(rain_notes)
            elif rainfall < r_lo:
                rain_notes = f"Rainfall {rainfall:.0f} mm is below optimal {r_lo:.0f}-{r_hi:.0f} mm; supplemental irrigation advised."
                negative_factors.append(rain_notes)
            else:
                rain_notes = f"High rainfall {rainfall:.0f} mm above optimal {r_lo:.0f}-{r_hi:.0f} mm; drainage/rot precautions needed."
                negative_factors.append(rain_notes)
            factor_scores["rainfall"] = {
                "score": rain_score, "weight": norm_weights["rainfall"],
                "is_missing": False,
                "status": context["provenance"].get("rainfall_mm", "OBSERVED"),
                "notes": rain_notes,
            }

        # 6. Temperature (& humidity stress) suitability
        temp = context.get("temperature_c")
        humidity = context.get("humidity_pct")
        if temp is None:
            temp_score = MISSING_FACTOR_SCORE
            temp_notes = "Temperature not provided."
            factor_scores["temperature"] = {
                "score": temp_score, "weight": norm_weights["temperature"],
                "is_missing": True, "status": "MISSING", "notes": temp_notes,
            }
        else:
            observed_weight += norm_weights["temperature"]
            temp_score = _score_range_linear(temp, profile.temp_optimal_c, profile.temp_tolerable_c)
            t_lo, t_hi = profile.temp_optimal_c
            hum_note = ""
            if humidity is not None:
                h_lo, h_hi = profile.humidity_optimal_pct
                if humidity > h_hi + 5 and profile.crop_id in ("ginger", "groundnut"):
                    temp_score = max(20.0, round(temp_score - 8.0, 1))
                    hum_note = f" High humidity ({humidity:.0f}%) elevates fungal/rhizome-rot disease pressure."
                    negative_factors.append(hum_note.strip())
                elif humidity < h_lo - 10:
                    temp_score = max(25.0, round(temp_score - 5.0, 1))
                    hum_note = f" Low relative humidity ({humidity:.0f}%) increases evapotranspiration demand."
                else:
                    hum_note = f" Humidity ({humidity:.0f}%) is within favorable bounds."

            if temp_score >= 80.0:
                temp_notes = f"Temperature {temp:.1f}°C fits optimal band ({t_lo:.0f}-{t_hi:.0f}°C).{hum_note}"
                positive_factors.append(temp_notes)
            else:
                temp_notes = f"Temperature {temp:.1f}°C outside optimal {t_lo:.0f}-{t_hi:.0f}°C.{hum_note}"
                negative_factors.append(temp_notes)
            factor_scores["temperature"] = {
                "score": temp_score, "weight": norm_weights["temperature"],
                "is_missing": False,
                "status": context["provenance"].get("temperature_c", "OBSERVED"),
                "notes": temp_notes,
            }

        # 7. Seasonal compatibility
        season = context.get("season")
        if season is None:
            sea_score = MISSING_FACTOR_SCORE
            sea_notes = f"Growing season not specified (primary Kerala seasons: {', '.join(profile.suitable_seasons)})."
            factor_scores["season"] = {
                "score": sea_score, "weight": norm_weights["season"],
                "is_missing": True, "status": "MISSING", "notes": sea_notes,
            }
        else:
            observed_weight += norm_weights["season"]
            if season in profile.suitable_seasons:
                sea_score = 100.0
                sea_notes = f"{season} is a primary recommended growing season for {profile.crop_name}."
                positive_factors.append(sea_notes)
            elif season in profile.secondary_seasons:
                sea_score = 68.0
                sea_notes = f"{season} is a secondary/conditional season for {profile.crop_name} requiring careful moisture/variety selection."
                positive_factors.append(sea_notes)
            else:
                sea_score = 30.0
                sea_notes = f"{season} is off-season for {profile.crop_name} (recommended: {', '.join(profile.suitable_seasons)})."
                negative_factors.append(sea_notes)
            factor_scores["season"] = {
                "score": sea_score, "weight": norm_weights["season"],
                "is_missing": False,
                "status": context["provenance"].get("season", "OBSERVED"),
                "notes": sea_notes,
            }

        # Weighted sum suitability score (0 - 100)
        weighted_score = round(
            sum(f["score"] * f["weight"] for f in factor_scores.values()),
            1,
        )

        # Cultivation area feasibility note (advisory only, does not inflate suitability)
        area_ha = context.get("area_ha")
        area_note = None
        if area_ha is not None and area_ha < profile.min_recommended_area_ha:
            area_note = (
                f"Entered area ({area_ha:.3f} ha) is small relative to typical field plots "
                f"(>={profile.min_recommended_area_ha:.2f} ha); better suited for homestead cultivation."
            )
            negative_factors.append(area_note)

        evidence_coverage_pct = round(observed_weight * 100.0, 1)
        confidence_level = self._classify_confidence(observed_weight, len(missing_inputs), 13)

        # Collect evidence source metadata
        sources_by_id = {s["source_id"]: s for s in self.data_service.get_official_sources()}
        evidence_sources: List[Dict[str, str]] = [
            {"source_id": sid, "name": sources_by_id[sid]["name"], "url": sources_by_id[sid]["url"]}
            for sid in profile.source_ids
            if sid in sources_by_id
        ]
        if db_bench.get("suitability_rows"):
            evidence_sources.append({
                "source_id": "crop_suitability_db",
                "name": db_bench["suitability_rows"][0].source_reference or "Database CropSuitability Benchmark",
                "url": "",
            })
        soil_res = context.get("soil_resolution") or {}
        if soil_res.get("status") == "AVAILABLE" and soil_res.get("source"):
            ev_type = soil_res.get("evidence_type") or soil_res.get("data_quality") or "ESTIMATED"
            evidence_sources.append({
                "source_id": f"soil_{(soil_res.get('source_classification') or 'resolved').lower()}",
                "name": f"[{ev_type}] {soil_res['source']}",
                "url": "",
            })

        explanation = (
            f"{profile.crop_name} scored {weighted_score}/100 ({self._classify_suitability(weighted_score)}) "
            f"with {confidence_level} confidence ({evidence_coverage_pct:.1f}% weighted agronomic evidence provided). "
            "Suitability measures agro-climatic compatibility only, not guaranteed yield or profit."
        )

        return {
            "crop_id": profile.crop_id,
            "crop_name": profile.crop_name,
            "canonical_market_name": profile.canonical_market_name,
            "category": profile.category,
            "status": "assessed",
            "suitability_score": weighted_score,
            "suitability_grade": self._classify_suitability(weighted_score),
            "confidence_level": confidence_level,
            "evidence_coverage_pct": evidence_coverage_pct,
            "factor_scores": factor_scores,
            "missing_inputs": missing_inputs,
            "positive_factors": positive_factors,
            "negative_factors": negative_factors,
            "area_advisory": area_note,
            "explanation": explanation,
            "evidence_sources": evidence_sources,
        }

    def assess_all(
        self,
        *,
        crop: Optional[str] = None,
        weights: Optional[SuitabilityWeights] = None,
        db: Optional[Session] = None,
        **env_kwargs: Any,
    ) -> Dict[str, Any]:
        """Resolves regional/farmer context and scores requested crop or all supported regional crops."""
        context = self.data_service.resolve_environmental_context(db=db, **env_kwargs)
        if crop:
            targets = [crop]
        else:
            targets = [p.crop_name for p in self.data_service.list_supported_crops()]

        assessments = [
            self.evaluate_crop(c_name, context=context, weights=weights, db=db)
            for c_name in targets
        ]
        assessments.sort(key=lambda x: x["suitability_score"], reverse=True)

        return {
            "state": context["state"],
            "district": context["district"],
            "taluk": context.get("taluk"),
            "season": context.get("season"),
            "weights_used": (weights or self.default_weights).normalized(),
            "resolved_context": {
                k: v for k, v in context.items() if k != "provenance"
            },
            "input_provenance": context["provenance"],
            "assessments": assessments,
        }


crop_suitability_service = CropSuitabilityService()

