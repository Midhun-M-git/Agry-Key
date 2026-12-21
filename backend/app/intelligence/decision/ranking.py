"""Versioned, Explainable, Evidence-Aware MCDA Crop Ranking Engine (Milestone 3).

Combines Stage A deterministic agronomic/resource feasibility gating (CropFeasibilityEngine)
with Stage B 7-criterion Multi-Criteria Decision Analysis, strict anti-double-counting
safeguards, missing-data provenance, risk breakdown, and sensitivity analysis.

Reuses Phase 2-5 services (CropSuitabilityService, YieldEstimationService,
CultivationCostService, FinancialDecisionService) without duplicating their logic.
"""

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple
from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.decision.catalog_adapter import CropCatalogAdapter, crop_catalog_adapter
from app.intelligence.decision.feasibility import CropFeasibilityEngine, crop_feasibility_engine
from app.intelligence.decision.models import (
    CropFeasibilityResult,
    FarmProfileSpec,
    FeasibilityStatus,
    RiskPreferenceLevel,
)
from app.intelligence.decision.ranking_models import (
    CriterionEvidenceStatus,
    CriterionScoreItem,
    CropRankingResponse,
    ExcludedCropReport,
    FinancialSummarySnapshot,
    MCDAWeightConfig,
    MCDA_ALGORITHM_VERSION,
    MIN_PRIMARY_EVIDENCE_COVERAGE_PCT,
    RankedCropRecommendation,
    RiskAssessmentBreakdown,
)
from app.intelligence.decision.ranking_sensitivity import analyze_rank_sensitivity
from app.intelligence.decision.units import (
    CanonicalUnit,
    UnitConversionError,
    price_to_inr_per_tonne,
    resolve_water_supply_observation,
    yield_to_tonnes_per_ha,
)
from app.models.economics import MarketPriceTrend, TransportCostIndex
from app.services.agricultural_data_service import AgriculturalDataService, agricultural_data_service
from app.services.crop_suitability_service import CropSuitabilityService, crop_suitability_service
from app.services.cultivation_cost_service import CultivationCostService, cultivation_cost_service
from app.services.financial_decision_service import FinancialDecisionService, financial_decision_service
from app.services.yield_estimation_service import YieldEstimationService, yield_estimation_service


def _piecewise_normalize(value: float, anchors: Sequence[Tuple[float, float]]) -> float:
    """Stable, outlier-clamped piecewise linear normalization in [0.0, 100.0] independent of candidate cohort."""
    if not math.isfinite(value):
        raise ValueError(f"Cannot normalize non-finite value: {value}")
    if value <= anchors[0][0]:
        return round(max(0.0, min(100.0, anchors[0][1])), 2)
    if value >= anchors[-1][0]:
        return round(max(0.0, min(100.0, anchors[-1][1])), 2)
    for (x0, y0), (x1, y1) in zip(anchors[:-1], anchors[1:]):
        if x0 <= value <= x1:
            span = x1 - x0
            if span <= 0:
                return round(y0, 2)
            interp = y0 + (y1 - y0) * ((value - x0) / span)
            return round(max(0.0, min(100.0, interp)), 2)
    return round(max(0.0, min(100.0, anchors[-1][1])), 2)


class MCDACropRankingEngine:
    """Two-stage Feasibility-Gated MCDA Crop Ranking & Sensitivity Analysis Engine."""

    ALGORITHM_VERSION = MCDA_ALGORITHM_VERSION
    MIN_EVIDENCE_COVERAGE_PCT = MIN_PRIMARY_EVIDENCE_COVERAGE_PCT

    # Reference knots (stable, documented, outlier-clamped, never cohort min-max)
    NET_RETURN_PER_HA_ANCHORS: Tuple[Tuple[float, float], ...] = (
        (-100000.0, 0.0),
        (0.0, 35.0),
        (100000.0, 65.0),
        (200000.0, 85.0),
        (400000.0, 100.0),
    )
    PRICE_RATIO_ANCHORS: Tuple[Tuple[float, float], ...] = (
        (0.75, 10.0),
        (0.90, 40.0),
        (1.00, 65.0),
        (1.10, 85.0),
        (1.25, 100.0),
    )
    BUDGET_UTILIZATION_ANCHORS: Tuple[Tuple[float, float], ...] = (
        (0.25, 100.0),
        (0.50, 90.0),
        (0.80, 70.0),
        (1.00, 45.0),
        (1.30, 10.0),
    )
    PRICE_CV_SAFETY_ANCHORS: Tuple[Tuple[float, float], ...] = (
        (0.0, 95.0),
        (5.0, 92.0),
        (15.0, 70.0),
        (30.0, 40.0),
        (55.0, 10.0),
    )
    YIELD_SPREAD_SAFETY_ANCHORS: Tuple[Tuple[float, float], ...] = (
        (10.0, 95.0),
        (25.0, 85.0),
        (45.0, 65.0),
        (80.0, 35.0),
        (120.0, 15.0),
    )
    MANDI_DISTANCE_ANCHORS: Tuple[Tuple[float, float], ...] = (
        (0.0, 100.0),
        (10.0, 95.0),
        (25.0, 80.0),
        (50.0, 55.0),
        (100.0, 25.0),
        (200.0, 5.0),
    )

    def __init__(
        self,
        *,
        feasibility_engine: Optional[CropFeasibilityEngine] = None,
        catalog_adapter: Optional[CropCatalogAdapter] = None,
        data_service: Optional[AgriculturalDataService] = None,
        suitability_service: Optional[CropSuitabilityService] = None,
        yield_service: Optional[YieldEstimationService] = None,
        cost_service: Optional[CultivationCostService] = None,
        financial_service: Optional[FinancialDecisionService] = None,
    ):
        self.feasibility_engine = feasibility_engine or crop_feasibility_engine
        self.catalog_adapter = catalog_adapter or crop_catalog_adapter
        self.data_service = data_service or agricultural_data_service
        self.suitability_service = suitability_service or crop_suitability_service
        self.yield_service = yield_service or yield_estimation_service
        self.cost_service = cost_service or cultivation_cost_service
        self.financial_service = financial_service or financial_decision_service

    @staticmethod
    def _resolve_climate_for_downstream(farm: FarmProfileSpec) -> Tuple[Optional[float], Optional[float], Optional[float]]:
        climate = farm.crop_cycle_forecast or farm.seasonal_climate_normal or farm.current_weather
        temp = climate.temperature_c if climate and climate.temperature_c is not None else farm.temperature_c
        rain = climate.rainfall_mm if climate and climate.rainfall_mm is not None else farm.rainfall_mm
        hum = climate.humidity_pct if climate and climate.humidity_pct is not None else farm.humidity_pct
        return temp, rain, hum

    def _score_agro_climatic(
        self,
        *,
        weight: float,
        suit_res: Dict[str, Any],
    ) -> CriterionScoreItem:
        """Criterion 1: Non-water agronomic & climate suitability (excludes water_availability to avoid double-counting)."""
        factors = suit_res.get("factor_scores", {})
        non_water_keys = ("soil_type", "soil_ph", "nutrients", "rainfall", "temperature", "season")
        obs_weight_sum = 0.0
        obs_score_sum = 0.0
        observed_names: List[str] = []

        for fk in non_water_keys:
            fdata = factors.get(fk)
            if fdata and not fdata.get("is_missing", True):
                fw = float(fdata.get("weight", 0.0))
                fs = float(fdata.get("score", 0.0))
                if fw > 0:
                    obs_weight_sum += fw
                    obs_score_sum += fw * fs
                    observed_names.append(fk)

        formula = (
            "Weighted mean of observed CropSuitabilityService factors excluding 'water_availability' "
            "(renormalized across soil_type, soil_ph, nutrients, rainfall, temperature, season) to prevent double-counting."
        )
        if not observed_names or obs_weight_sum <= 0:
            return CriterionScoreItem(
                criterion_id="agro_climatic_suitability",
                criterion_name="Agro-climatic suitability",
                direction="higher_is_better",
                weight=weight,
                raw_value=None,
                raw_unit="score(0-100)",
                normalized_score=None,
                weighted_contribution=None,
                evidence_status=CriterionEvidenceStatus.MISSING,
                missing_data_reason="No observed non-water soil/season/climate suitability factors available.",
                normalization_formula=formula,
                explanation="Cannot evaluate agro-climatic suitability without observed soil, season, or climate inputs.",
            )

        norm_score = round(max(0.0, min(100.0, obs_score_sum / obs_weight_sum)), 2)
        ev_status = CriterionEvidenceStatus.OBSERVED if len(observed_names) >= 4 else CriterionEvidenceStatus.PARTIAL
        return CriterionScoreItem(
            criterion_id="agro_climatic_suitability",
            criterion_name="Agro-climatic suitability",
            direction="higher_is_better",
            weight=weight,
            raw_value=norm_score,
            raw_unit="score(0-100)",
            normalized_score=norm_score,
            weighted_contribution=round(weight * norm_score, 4),
            evidence_status=ev_status,
            source_provenance="CropSuitabilityService (excluding water_availability)",
            missing_data_reason=(
                None if len(observed_names) == len(non_water_keys)
                else f"Observed {len(observed_names)}/{len(non_water_keys)} non-water agronomic factors ({', '.join(observed_names)})."
            ),
            normalization_formula=formula,
            explanation=f"Agro-climatic suitability scored {norm_score}/100 across {len(observed_names)} observed soil/season/climate factors.",
        )

    def _score_water_suitability(
        self,
        *,
        weight: float,
        feasibility: CropFeasibilityResult,
        suit_res: Dict[str, Any],
        area_ha: float,
    ) -> CriterionScoreItem:
        """Criterion 2: Water & irrigation suitability combining farm water balance and drainage fit."""
        wb = feasibility.water_balance
        wat_factor = suit_res.get("factor_scores", {}).get("water_availability", {})
        formula = (
            "Dimensionally consistent ratio: (farm_m3 / (area_ha * net_req_m3_per_ha)) for farm-total water, "
            "or (avail_m3_per_ha / net_req_m3_per_ha) for per-ha water, piecewise-normalized "
            "[0->0, 0.5->40, 1.0->80, 1.5->100]; 0 m3/ha net irrigation -> 100. "
            "Fallback uses CropSuitabilityService water_availability only when fully OBSERVED."
        )
        per_ha_units = {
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

        if wb is not None and wb.actual_irrigation_requirement_m3_per_ha.is_available:
            req_obs = wb.actual_irrigation_requirement_m3_per_ha
            req_unit = (req_obs.unit or "").strip().lower()
            if req_unit not in per_ha_units or req_obs.value is None or not math.isfinite(float(req_obs.value)) or float(req_obs.value) < 0:
                return CriterionScoreItem(
                    criterion_id="water_suitability",
                    criterion_name="Water suitability",
                    direction="higher_is_better",
                    weight=weight,
                    raw_value=None,
                    raw_unit=req_obs.unit or CanonicalUnit.CUBIC_METRE_PER_HA.value,
                    normalized_score=None,
                    weighted_contribution=None,
                    evidence_status=CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH,
                    missing_data_reason=f"Invalid or non-canonical net irrigation unit '{req_obs.unit}' (expected m3/ha).",
                    normalization_formula=formula,
                    explanation="Water suitability rejected due to incompatible irrigation requirement unit.",
                )

            net_req = float(req_obs.value)
            avail_obs = wb.available_irrigation_water_m3
            avail_val = avail_obs.value if avail_obs.is_available else None

            if net_req == 0.0:
                score = 100.0
                return CriterionScoreItem(
                    criterion_id="water_suitability",
                    criterion_name="Water suitability",
                    direction="higher_is_better",
                    weight=weight,
                    raw_value={
                        "net_irrigation_m3_per_ha": 0.0,
                        "available_water": avail_val,
                        "available_unit": avail_obs.unit if avail_obs.is_available else None,
                    },
                    raw_unit="m3/ha",
                    normalized_score=score,
                    weighted_contribution=round(weight * score, 4),
                    evidence_status=CriterionEvidenceStatus.OBSERVED,
                    source_provenance="WaterBalanceBreakdown (0 m3/ha net irrigation needed)",
                    normalization_formula=formula,
                    explanation="Effective rainfall & soil moisture satisfy full crop water demand (0 m3/ha net irrigation needed).",
                )

            if avail_val is not None:
                try:
                    w_mode, w_norm_val, w_canon_unit = resolve_water_supply_observation(avail_val, avail_obs.unit)
                except UnitConversionError as exc:
                    return CriterionScoreItem(
                        criterion_id="water_suitability",
                        criterion_name="Water suitability",
                        direction="higher_is_better",
                        weight=weight,
                        raw_value=None,
                        raw_unit=avail_obs.unit,
                        normalized_score=None,
                        weighted_contribution=None,
                        evidence_status=CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH,
                        missing_data_reason=f"Incompatible available water unit '{avail_obs.unit}': {exc}",
                        normalization_formula=formula,
                        explanation="Water suitability omitted because supplied water unit cannot reconcile with m3 or m3/ha.",
                    )

                if w_mode == "per_ha":
                    ratio = w_norm_val / net_req
                    raw_payload = {
                        "water_coverage_ratio": round(ratio, 3),
                        "comparison_basis": "per_hectare",
                        "net_irrigation_m3_per_ha": net_req,
                        "available_m3_per_ha": w_norm_val,
                        "unit": w_canon_unit,
                    }
                    expl = f"Per-hectare water supply covers {ratio * 100:.0f}% of {net_req:.1f} m3/ha net irrigation need"
                else:
                    if area_ha <= 0 or not math.isfinite(area_ha):
                        return CriterionScoreItem(
                            criterion_id="water_suitability",
                            criterion_name="Water suitability",
                            direction="higher_is_better",
                            weight=weight,
                            raw_value=None,
                            raw_unit="ratio",
                            normalized_score=None,
                            weighted_contribution=None,
                            evidence_status=CriterionEvidenceStatus.MISSING,
                            missing_data_reason="Valid positive farm area (ha) required to compare farm-total m3 supply vs m3/ha demand.",
                            normalization_formula=formula,
                            explanation="Water suitability cannot be normalized without positive land area.",
                        )
                    needed_total = max(1e-6, area_ha * net_req)
                    ratio = w_norm_val / needed_total
                    raw_payload = {
                        "water_coverage_ratio": round(ratio, 3),
                        "comparison_basis": "farm_total",
                        "net_irrigation_m3_per_ha": net_req,
                        "needed_total_m3": round(needed_total, 2),
                        "available_m3": w_norm_val,
                        "unit": w_canon_unit,
                    }
                    expl = f"Farm water supply covers {ratio * 100:.0f}% of full-plot net irrigation requirement"

                score = _piecewise_normalize(ratio, ((0.0, 0.0), (0.5, 40.0), (1.0, 80.0), (1.5, 100.0)))
                return CriterionScoreItem(
                    criterion_id="water_suitability",
                    criterion_name="Water suitability",
                    direction="higher_is_better",
                    weight=weight,
                    raw_value=raw_payload,
                    raw_unit="ratio",
                    normalized_score=score,
                    weighted_contribution=round(weight * score, 4),
                    evidence_status=CriterionEvidenceStatus.OBSERVED,
                    source_provenance="WaterBalanceBreakdown (dimensionally validated net irrigation vs farm supply)",
                    normalization_formula=formula,
                    explanation=f"{expl} ({score}/100).",
                )

        if wat_factor and not wat_factor.get("is_missing", True) and wat_factor.get("status") == "OBSERVED":
            f_score = round(max(0.0, min(100.0, float(wat_factor["score"]))), 2)
            return CriterionScoreItem(
                criterion_id="water_suitability",
                criterion_name="Water suitability",
                direction="higher_is_better",
                weight=weight,
                raw_value=f_score,
                raw_unit="score(0-100)",
                normalized_score=f_score,
                weighted_contribution=round(weight * f_score, 4),
                evidence_status=CriterionEvidenceStatus.OBSERVED,
                source_provenance="CropSuitabilityService (water_availability observed factor)",
                missing_data_reason="Volumetric m3/ha water balance incomplete (effective rainfall or supply volume unavailable); scored using observed irrigation capability and drainage.",
                normalization_formula=formula,
                explanation=wat_factor.get("notes") or f"Water & drainage suitability scored {f_score}/100.",
            )

        return CriterionScoreItem(
            criterion_id="water_suitability",
            criterion_name="Water suitability",
            direction="higher_is_better",
            weight=weight,
            raw_value=None,
            raw_unit="m3/ha",
            normalized_score=None,
            weighted_contribution=None,
            evidence_status=CriterionEvidenceStatus.MISSING,
            missing_data_reason="Volumetric water balance incomplete (effective rainfall, soil moisture, or supply missing) and observed irrigation/drainage unavailable.",
            normalization_formula=formula,
            explanation="Water suitability omitted due to incomplete water balance without hidden default fill values.",
        )

    def _score_market_opportunity(
        self,
        *,
        weight: float,
        price_info: Dict[str, Any],
    ) -> CriterionScoreItem:
        """Criterion 3: Price momentum vs historical mean + empirical price band position (excludes net profit)."""
        formula = (
            "Weighted blend (70% price ratio expected/historical_avg anchored at [0.75->10, 1.0->65, 1.25->100]; "
            "30% empirical spot band position [min,max] when >=3 dates, max>min, and observed price mode). "
            "Validated forecasts use forecast/historical ratio without mixing forecast PI bounds as spot range."
        )
        p_status = price_info.get("price_status")
        if p_status == "unavailable" or not price_info.get("expected_price"):
            return CriterionScoreItem(
                criterion_id="market_opportunity",
                criterion_name="Market opportunity",
                direction="higher_is_better",
                weight=weight,
                raw_value=None,
                raw_unit=price_info.get("price_unit"),
                normalized_score=None,
                weighted_contribution=None,
                evidence_status=CriterionEvidenceStatus.MISSING,
                missing_data_reason=price_info.get("reason") or "No market price or forecast observations available.",
                normalization_formula=formula,
                explanation="Market opportunity cannot be scored without observed historical series or validated forecasts.",
            )

        exp_p = float(price_info["expected_price"])
        hist_avg = price_info.get("historical_average_price")
        n_dates = int(price_info.get("distinct_observation_dates", 0))
        scen_range = price_info.get("scenario_price_range")
        p_unit = (price_info.get("price_unit") or "").strip().lower()
        hist_unit = (price_info.get("historical_price_unit") or p_unit).strip().lower()
        currency = str(price_info.get("currency") or "INR").strip().upper()
        hist_currency = str(price_info.get("historical_currency") or currency).strip().upper()
        if currency != hist_currency:
            return CriterionScoreItem(
                criterion_id="market_opportunity",
                criterion_name="Market opportunity",
                direction="higher_is_better",
                weight=weight,
                raw_value=None,
                raw_unit=price_info.get("price_unit"),
                normalized_score=None,
                weighted_contribution=None,
                evidence_status=CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH,
                source_provenance=price_info.get("price_source"),
                missing_data_reason=f"Currency mismatch between current ({currency}) and historical ({hist_currency}) prices.",
                normalization_formula=formula,
                explanation="Market opportunity omitted due to currency mismatch.",
            )

        if hist_avg is None or float(hist_avg) <= 0 or n_dates < 2:
            return CriterionScoreItem(
                criterion_id="market_opportunity",
                criterion_name="Market opportunity",
                direction="higher_is_better",
                weight=weight,
                raw_value={"expected_price": exp_p, "distinct_observation_dates": n_dates},
                raw_unit=price_info.get("price_unit"),
                normalized_score=None,
                weighted_contribution=None,
                evidence_status=CriterionEvidenceStatus.MISSING,
                source_provenance=price_info.get("price_source"),
                missing_data_reason="Multi-date historical price series (<2 dates) unavailable to establish market price trend.",
                normalization_formula=formula,
                explanation="Single market snapshot cannot validate price momentum or market opportunity.",
            )

        hist_avg_f = float(hist_avg)
        if p_unit != hist_unit:
            try:
                exp_cmp = price_to_inr_per_tonne(exp_p, p_unit)
                hist_cmp = price_to_inr_per_tonne(hist_avg_f, hist_unit)
                cmp_unit = CanonicalUnit.INR_PER_TONNE.value
            except UnitConversionError as exc:
                return CriterionScoreItem(
                    criterion_id="market_opportunity",
                    criterion_name="Market opportunity",
                    direction="higher_is_better",
                    weight=weight,
                    raw_value=None,
                    raw_unit=price_info.get("price_unit"),
                    normalized_score=None,
                    weighted_contribution=None,
                    evidence_status=CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH,
                    source_provenance=price_info.get("price_source"),
                    missing_data_reason=f"Price unit mismatch ('{p_unit}' vs '{hist_unit}'): {exc}",
                    normalization_formula=formula,
                    explanation="Market opportunity omitted because price and historical baseline units cannot be reconciled.",
                )
        else:
            exp_cmp = exp_p
            hist_cmp = hist_avg_f
            cmp_unit = p_unit or price_info.get("price_unit")

        is_forecast_mode = p_status == "forecast" or bool(price_info.get("forecast_available"))
        is_stale = bool(price_info.get("is_stale")) or (str(price_info.get("data_quality") or "").upper() == "STALE")
        win_start = price_info.get("observation_window_start")
        win_end = price_info.get("observation_window_end")
        win_label = f"{win_start}..{win_end}" if win_start and win_end else (price_info.get("observation_date") or "unspecified window")

        ratio = exp_cmp / hist_cmp
        trend_score = _piecewise_normalize(ratio, self.PRICE_RATIO_ANCHORS)
        sub_scores = [(0.70, trend_score)]
        pos_pct: Optional[float] = None
        band_omitted_reason: Optional[str] = None

        if is_forecast_mode or price_info.get("scenario_price_basis") == "validated_forecast_interval":
            band_omitted_reason = "Using validated forecast vs historical mean; forecast interval bounds kept separate from empirical spot band."
        elif n_dates < 3:
            band_omitted_reason = "Fewer than 3 distinct historical observation dates; empirical price band omitted."
        elif not scen_range or scen_range.get("optimistic") is None or scen_range.get("conservative") is None:
            band_omitted_reason = "Empirical historical min/max range unavailable."
        else:
            p_lo = float(scen_range["conservative"])
            p_hi = float(scen_range["optimistic"])
            if p_hi <= p_lo:
                band_omitted_reason = "Historical prices across observation dates are uniform (max == min); empirical band position omitted cleanly."
            else:
                if p_unit != hist_unit:
                    try:
                        p_lo = price_to_inr_per_tonne(p_lo, p_unit)
                        p_hi = price_to_inr_per_tonne(p_hi, p_unit)
                    except UnitConversionError:
                        p_lo = p_hi = 0.0
                if p_hi > p_lo:
                    pos_pct = max(0.0, min(100.0, ((exp_cmp - p_lo) / (p_hi - p_lo)) * 100.0))
                    sub_scores.append((0.30, round(pos_pct, 2)))
                else:
                    band_omitted_reason = "Historical price band could not be reconciled cleanly across units."

        w_sum = sum(sw for sw, _ in sub_scores)
        final_score = round(sum(sw * sv for sw, sv in sub_scores) / w_sum, 2)

        notes: List[str] = []
        if is_stale:
            notes.append("Underlying market observations are marked STALE.")
        if band_omitted_reason:
            notes.append(band_omitted_reason)

        ev_status = CriterionEvidenceStatus.OBSERVED if (len(sub_scores) == 2 and not is_stale and not is_forecast_mode) else CriterionEvidenceStatus.PARTIAL
        return CriterionScoreItem(
            criterion_id="market_opportunity",
            criterion_name="Market opportunity",
            direction="higher_is_better",
            weight=weight,
            raw_value={
                "price_to_hist_avg_ratio": round(ratio, 3),
                "distinct_dates": n_dates,
                "band_position_pct": round(pos_pct, 1) if pos_pct is not None else None,
                "comparison_mode": "validated_forecast_vs_historical" if is_forecast_mode else "observed_latest_vs_historical",
                "unit": cmp_unit,
                "currency": currency,
                "observation_window_start": win_start,
                "observation_window_end": win_end,
                "is_stale": is_stale,
            },
            raw_unit="ratio",
            normalized_score=final_score,
            weighted_contribution=round(weight * final_score, 4),
            evidence_status=ev_status,
            source_provenance=f"{price_info.get('price_source')} ({win_label})",
            missing_data_reason=" ".join(notes) if notes else None,
            normalization_formula=formula,
            explanation=(
                f"{'Validated forecast' if is_forecast_mode else 'Observed latest'} price is "
                f"{(ratio - 1.0) * 100:+.1f}% vs {n_dates}-date ({win_label}) historical mean in {currency}/{cmp_unit} "
                f"(non-profit market signal {final_score}/100)."
            ),
        )

    def _score_expected_net_return(
        self,
        *,
        weight: float,
        fin_res: Dict[str, Any],
    ) -> CriterionScoreItem:
        """Criterion 4: Standardized expected net return (INR/ha)."""
        formula = (
            "Piecewise linear normalization over canonical net return INR/hectare anchors: "
            "[-100k->0, 0->35, +100k->65, +200k->85, >=+400k->100]."
        )
        profit_ha = fin_res.get("profit_per_hectare_inr")
        status = fin_res.get("status")
        if profit_ha is None or status != "complete":
            miss_list = fin_res.get("missing_information", [])
            is_unit_issue = (
                status == "unsupported_unit"
                or "standardized_tonnes_per_ha_yield" in miss_list
            )
            ev_stat = (
                CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH
                if is_unit_issue
                else CriterionEvidenceStatus.MISSING
            )
            return CriterionScoreItem(
                criterion_id="expected_net_return",
                criterion_name="Expected net return",
                direction="higher_is_better",
                weight=weight,
                raw_value=None,
                raw_unit=CanonicalUnit.INR_PER_HA.value,
                normalized_score=None,
                weighted_contribution=None,
                evidence_status=ev_stat,
                missing_data_reason=fin_res.get("explanation") or f"Incomplete financial data ({', '.join(miss_list[:3])}).",
                normalization_formula=formula,
                explanation="Expected net return per hectare is unavailable without complete yield, unit-matched price, and costs.",
            )

        p_ha = float(profit_ha)
        score = _piecewise_normalize(p_ha, self.NET_RETURN_PER_HA_ANCHORS)
        conf = fin_res.get("confidence_level", "LOW")
        ev = CriterionEvidenceStatus.ESTIMATED if conf == "LOW" else CriterionEvidenceStatus.OBSERVED
        return CriterionScoreItem(
            criterion_id="expected_net_return",
            criterion_name="Expected net return",
            direction="higher_is_better",
            weight=weight,
            raw_value=round(p_ha, 2),
            raw_unit=CanonicalUnit.INR_PER_HA.value,
            normalized_score=score,
            weighted_contribution=round(weight * score, 4),
            evidence_status=ev,
            source_provenance="FinancialDecisionService (yield × marketable% × price - total_costs)",
            normalization_formula=formula,
            explanation=f"Expected net return ₹{p_ha:,.2f}/ha normalized to {score}/100.",
        )

    def _score_cost_suitability(
        self,
        *,
        weight: float,
        fin_res: Dict[str, Any],
        farm: FarmProfileSpec,
    ) -> CriterionScoreItem:
        """Criterion 5: Capital affordability vs verified farm budget — omits if unconfigured to avoid profit/BCR double-counting."""
        formula = (
            "Budget affordability utilization ratio u = cost / verified_budget "
            "normalized at [<=0.25->100, 0.50->90, 0.80->70, 1.00->45, >=1.30->10]. "
            "Marked MISSING when no verified budget exists (no BCR/profit proxy)."
        )
        budget_configured = farm.budget is not None and farm.budget.is_configured
        budget_obs = farm.budget.available_budget_inr if farm.budget is not None else None
        avail_budget = budget_obs.value if budget_obs is not None and budget_obs.is_available else None
        total_costs = fin_res.get("total_costs_inr")
        cost_per_ha = fin_res.get("cost_per_hectare_inr")
        if cost_per_ha is None and total_costs is not None:
            area_ha = farm.land.total_available_ha.value or 1.0
            if area_ha > 0:
                cost_per_ha = float(total_costs) / float(area_ha)

        if budget_configured and avail_budget is not None:
            b_unit = (budget_obs.unit if budget_obs is not None else CanonicalUnit.INR.value).strip().lower().replace("₹", "inr").replace("rs", "inr")
            if b_unit in ("inr/ha", "inr/hectare"):
                target_cost = cost_per_ha
                budget_basis = "INR/ha"
            elif b_unit in ("inr", "total", "inr/total"):
                target_cost = total_costs
                budget_basis = "INR"
            else:
                return CriterionScoreItem(
                    criterion_id="cultivation_cost_suitability",
                    criterion_name="Cultivation cost suitability",
                    direction="higher_is_better",
                    weight=weight,
                    raw_value=None,
                    raw_unit=budget_obs.unit if budget_obs else "ratio",
                    normalized_score=None,
                    weighted_contribution=None,
                    evidence_status=CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH,
                    missing_data_reason=f"Unsupported budget unit '{budget_obs.unit if budget_obs else None}' (expected INR or INR/ha).",
                    normalization_formula=formula,
                    explanation="Cultivation cost suitability omitted due to incompatible budget unit.",
                )

            if float(avail_budget) > 0 and target_cost is not None:
                u = float(target_cost) / float(avail_budget)
                score = _piecewise_normalize(u, self.BUDGET_UTILIZATION_ANCHORS)
                return CriterionScoreItem(
                    criterion_id="cultivation_cost_suitability",
                    criterion_name="Cultivation cost suitability",
                    direction="higher_is_better",
                    weight=weight,
                    raw_value={
                        "budget_utilization_ratio": round(u, 3),
                        "cost_amount": float(target_cost),
                        "budget_amount": float(avail_budget),
                        "budget_unit": budget_basis,
                    },
                    raw_unit="ratio",
                    normalized_score=score,
                    weighted_contribution=round(weight * score, 4),
                    evidence_status=CriterionEvidenceStatus.OBSERVED,
                    source_provenance="CultivationCostService vs verified FarmProfileSpec.budget",
                    normalization_formula=formula,
                    explanation=f"Cultivation outlay uses {u * 100:.1f}% of verified capital budget in {budget_basis} (affordability {score}/100).",
                )

        reason = (
            "Configured budget limit (INR) is missing or non-positive; avoiding revenue/cost BCR proxy."
            if budget_configured
            else "Verified farm capital budget not configured; criterion marked MISSING to avoid double-counting expected net return via BCR."
        )
        return CriterionScoreItem(
            criterion_id="cultivation_cost_suitability",
            criterion_name="Cultivation cost suitability",
            direction="higher_is_better",
            weight=weight,
            raw_value=None,
            raw_unit="ratio",
            normalized_score=None,
            weighted_contribution=None,
            evidence_status=CriterionEvidenceStatus.MISSING,
            missing_data_reason=reason,
            normalization_formula=formula,
            explanation="Cultivation cost suitability omitted without a verified farm budget (no BCR/profit double-counting).",
        )

    def _score_production_and_price_risk(
        self,
        *,
        weight: float,
        yield_res: Dict[str, Any],
        fin_res: Dict[str, Any],
        price_info: Dict[str, Any],
    ) -> Tuple[CriterionScoreItem, RiskAssessmentBreakdown]:
        """Criterion 6: Production & price uncertainty safety score (100 = lowest uncertainty/downside)."""
        formula = (
            "Average of available empirical risk components (100 = lowest risk): "
            "(a) multi-date price volatility CV% or promoted forecast 80% interval width% anchored [<=5%->92, 15%->70, 30%->40, >=55%->10]; "
            "(b) unit-validated yield range spread% [(max-min)/expected*100 anchored [<=10%->95, 45%->65, >=120%->15]; "
            "plus downside negative-return penalty (-15, floor 5) only when valid conservative scenario projects net loss."
        )
        components: List[Tuple[str, float]] = []
        risk_notes: List[str] = list(fin_res.get("risk_factors", []))
        yield_unit_mismatch = False

        # Yield range uncertainty (requires min, expected > 0, max >= min, and compatible mass/area yield unit)
        yr = yield_res.get("expected_yield_range")
        yield_range_out: Optional[Dict[str, float]] = None
        if isinstance(yr, dict) and yr.get("min") is not None and yr.get("expected") is not None and yr.get("max") is not None:
            y_unit = yield_res.get("yield_unit") or "tonnes/hectare"
            try:
                y_min = yield_to_tonnes_per_ha(float(yr["min"]), y_unit)
                y_exp = yield_to_tonnes_per_ha(float(yr["expected"]), y_unit)
                y_max = yield_to_tonnes_per_ha(float(yr["max"]), y_unit)
                if y_exp > 0 and y_max >= y_min:
                    yield_range_out = {"min": y_min, "expected": y_exp, "max": y_max}
                    spread_pct = ((y_max - y_min) / y_exp) * 100.0
                    components.append(("yield_spread", _piecewise_normalize(spread_pct, self.YIELD_SPREAD_SAFETY_ANCHORS)))
            except (UnitConversionError, ValueError):
                yield_unit_mismatch = True

        # Price volatility CV (requires >= 2 distinct dates) OR promoted/validated forecast interval width
        cv_pct = price_info.get("volatility_cv")
        n_dates = int(price_info.get("distinct_observation_dates", 0))
        fc_width_pct: Optional[float] = None
        if (
            price_info.get("forecast_available") is True
            and price_info.get("price_status") == "forecast"
            and price_info.get("model_version")
            and isinstance(price_info.get("scenario_price_range"), dict)
        ):
            sr = price_info["scenario_price_range"]
            exp_p = float(price_info.get("expected_price") or 0.0)
            if sr.get("optimistic") is not None and sr.get("conservative") is not None and exp_p > 0:
                hi_p, lo_p = float(sr["optimistic"]), float(sr["conservative"])
                if hi_p >= lo_p:
                    fc_width_pct = round(((hi_p - lo_p) / exp_p) * 100.0, 2)
                    # Convert 80% interval full width (~2*1.28*sigma -> ~2.56*CV) back into CV scale roughly comparable
                    approx_dispersion = fc_width_pct / 2.5
                    components.append(("forecast_uncertainty", _piecewise_normalize(approx_dispersion, self.PRICE_CV_SAFETY_ANCHORS)))
        elif cv_pct is not None and float(cv_pct) >= 0 and n_dates >= 2:
            components.append(("price_volatility_cv", _piecewise_normalize(float(cv_pct), self.PRICE_CV_SAFETY_ANCHORS)))

        # Scenario downside checks (strictly gated on valid available conservative scenario)
        scenarios = fin_res.get("scenarios")
        scen_status = fin_res.get("scenarios_status")
        valid_scenarios = (
            isinstance(scenarios, dict)
            and (scen_status is None or scen_status == "available")
            and isinstance(scenarios.get("conservative"), dict)
            and scenarios["conservative"].get("net_profit_inr") is not None
        )
        cons_ret = float(scenarios["conservative"]["net_profit_inr"]) if valid_scenarios else None
        opt_ret = (
            float(scenarios["optimistic"]["net_profit_inr"])
            if valid_scenarios and isinstance(scenarios.get("optimistic"), dict) and scenarios["optimistic"].get("net_profit_inr") is not None
            else None
        )
        exp_ret = fin_res.get("expected_net_return_inr") if "expected_net_return_inr" in fin_res else fin_res.get("expected_net_profit_inr")
        downside_spread = (
            round(float(exp_ret) - cons_ret, 2)
            if exp_ret is not None and cons_ret is not None
            else None
        )
        if cons_ret is not None and cons_ret < 0:
            risk_notes.append(f"Conservative downside scenario projects a net loss (₹{cons_ret:,.2f}).")

        cost_prov = (fin_res.get("data_provenance") or {}).get("cost_summary") or {}
        est_cats = int(cost_prov.get("estimated_categories", 0))
        miss_cats = int(cost_prov.get("missing_categories", 0))
        cost_unc_note = None
        if est_cats > 0 or miss_cats > 0:
            cost_unc_note = f"{est_cats} estimated and {miss_cats} missing cost categories out of 13."

        if not components:
            ev_missing = CriterionEvidenceStatus.UNAVAILABLE_UNIT_MISMATCH if yield_unit_mismatch else CriterionEvidenceStatus.MISSING
            miss_msg = (
                f"Incompatible yield unit '{yield_res.get('yield_unit')}' and no multi-date price dispersion/forecast interval."
                if yield_unit_mismatch
                else "Neither multi-date price dispersion/validated forecast intervals nor valid yield uncertainty range available."
            )
            risk_bd = RiskAssessmentBreakdown(
                expected_return_inr=exp_ret,
                conservative_return_inr=cons_ret,
                optimistic_return_inr=opt_ret,
                downside_spread_inr=downside_spread,
                yield_range_t_ha=yield_range_out,
                price_volatility_cv_pct=cv_pct if n_dates >= 2 else None,
                forecast_interval_width_pct=fc_width_pct,
                cost_uncertainty_note=cost_unc_note,
                risk_safety_score=None,
                risks=risk_notes,
            )
            crit = CriterionScoreItem(
                criterion_id="production_and_price_risk",
                criterion_name="Production and price risk",
                direction="lower_risk_higher_score",
                weight=weight,
                raw_value=None,
                raw_unit="risk_safety(0-100)",
                normalized_score=None,
                weighted_contribution=None,
                evidence_status=ev_missing,
                missing_data_reason=miss_msg,
                normalization_formula=formula,
                explanation="Production & price risk score omitted due to missing empirical dispersion data.",
            )
            return crit, risk_bd

        avg_safety = round(sum(val for _, val in components) / len(components), 2)
        if cons_ret is not None and cons_ret < 0:
            # Penalize downside loss scenarios explicitly without inventing failure probability
            avg_safety = round(max(5.0, avg_safety - 15.0), 2)

        ev_status = CriterionEvidenceStatus.OBSERVED if len(components) >= 2 else CriterionEvidenceStatus.PARTIAL
        risk_bd = RiskAssessmentBreakdown(
            expected_return_inr=exp_ret,
            conservative_return_inr=cons_ret,
            optimistic_return_inr=opt_ret,
            downside_spread_inr=downside_spread,
            yield_range_t_ha=yield_range_out,
            price_volatility_cv_pct=cv_pct if n_dates >= 2 else None,
            forecast_interval_width_pct=fc_width_pct,
            cost_uncertainty_note=cost_unc_note,
            risk_safety_score=avg_safety,
            risks=risk_notes,
        )
        crit = CriterionScoreItem(
            criterion_id="production_and_price_risk",
            criterion_name="Production and price risk",
            direction="lower_risk_higher_score",
            weight=weight,
            raw_value={
                "yield_range_t_ha": yield_range_out,
                "price_volatility_cv_pct": cv_pct if n_dates >= 2 else None,
                "forecast_interval_width_pct": fc_width_pct,
                "price_observation_window": (
                    f"{price_info.get('observation_window_start')}..{price_info.get('observation_window_end')}"
                    if price_info.get("observation_window_start") and price_info.get("observation_window_end")
                    else None
                ),
            },
            raw_unit="risk_safety(0-100)",
            normalized_score=avg_safety,
            weighted_contribution=round(weight * avg_safety, 4),
            evidence_status=ev_status,
            source_provenance="YieldEstimationService (t/ha) + MarketPriceTrend dispersion / Promoted Forecaster intervals",
            missing_data_reason=None if len(components) >= 2 else "Only one uncertainty dimension (yield or price) observed.",
            normalization_formula=formula,
            explanation=f"Lower-risk stability score {avg_safety}/100 across {len(components)} observed uncertainty factor(s).",
        )
        return crit, risk_bd

    def _score_market_accessibility(
        self,
        *,
        weight: float,
        mandi_distance_km: Optional[float],
        preferred_market: Optional[str],
        district: str,
        db: Optional[Session],
    ) -> CriterionScoreItem:
        """Criterion 7: Distance & transport accessibility to selling mandi."""
        formula = (
            "Piecewise linear normalization over distance_km to selling mandi "
            "[0km->100, 10km->95, 25km->80, 50km->55, 100km->25, >=200km->5]."
        )
        resolved_dist = mandi_distance_km
        source_lbl = "Farmer / Caller Provided Distance"
        if resolved_dist is None and db is not None:
            t_q = db.query(TransportCostIndex).filter(
                TransportCostIndex.from_district.ilike(f"%{district}%")
            )
            if preferred_market and preferred_market.strip():
                t_q = t_q.filter(TransportCostIndex.to_mandi.ilike(f"%{preferred_market.strip()}%"))
            row = t_q.order_by(TransportCostIndex.distance_km.asc()).first()
            if row is not None:
                resolved_dist = float(row.distance_km)
                source_lbl = f"TransportCostIndex ({row.to_mandi})"

        if resolved_dist is None:
            return CriterionScoreItem(
                criterion_id="market_accessibility",
                criterion_name="Market accessibility",
                direction="higher_is_better",
                weight=weight,
                raw_value=None,
                raw_unit="km",
                normalized_score=None,
                weighted_contribution=None,
                evidence_status=CriterionEvidenceStatus.MISSING,
                missing_data_reason="Mandi distance (km) and district TransportCostIndex route unavailable.",
                normalization_formula=formula,
                explanation="Market accessibility not scored because mandi distance is unknown.",
            )

        score = _piecewise_normalize(float(resolved_dist), self.MANDI_DISTANCE_ANCHORS)
        return CriterionScoreItem(
            criterion_id="market_accessibility",
            criterion_name="Market accessibility",
            direction="higher_is_better",
            weight=weight,
            raw_value=round(float(resolved_dist), 2),
            raw_unit="km",
            normalized_score=score,
            weighted_contribution=round(weight * score, 4),
            evidence_status=CriterionEvidenceStatus.OBSERVED,
            source_provenance=source_lbl,
            normalization_formula=formula,
            explanation=f"Mandi distance {float(resolved_dist):.1f} km yields accessibility score {score}/100.",
        )

    @staticmethod
    def _build_rank_explanations(ranked_list: List[RankedCropRecommendation]) -> List[RankedCropRecommendation]:
        """Generates comparative explanations showing why higher-ranked crops outperformed peers."""
        if not ranked_list:
            return ranked_list
        if len(ranked_list) == 1:
            c0 = ranked_list[0]
            expl = (
                f"Ranked #1 (sole {c0.feasibility_status.value} candidate) with "
                f"{'score ' + str(c0.total_score) + '/100' if c0.total_score is not None else 'no composite score'} "
                f"and {c0.evidence_coverage_pct:.1f}% weighted criteria coverage."
            )
            return [c0.model_copy(update={"rank_explanation": expl})]

        updated: List[RankedCropRecommendation] = []
        top = ranked_list[0]
        runner_up = ranked_list[1]
        top_map = {cs.criterion_id: cs for cs in top.criterion_scores}

        for idx, item in enumerate(ranked_list):
            if idx == 0:
                peer = runner_up
                peer_map = {cs.criterion_id: cs for cs in peer.criterion_scores}
                diffs: List[Tuple[float, str]] = []
                for k, cs in top_map.items():
                    ps = peer_map.get(k)
                    if cs.weighted_contribution is not None and ps and ps.weighted_contribution is not None:
                        delta = cs.weighted_contribution - ps.weighted_contribution
                        if delta > 0.25:
                            diffs.append((delta, f"{cs.criterion_name} (+{delta:.1f} pts)"))
                diffs.sort(key=lambda x: x[0], reverse=True)
                adv_text = ", ".join(x[1] for x in diffs[:3]) if diffs else "higher evidence coverage / deterministic tie-break"
                expl = (
                    f"Ranked #1 above #{peer.priority_rank} {peer.crop_name} "
                    f"({item.total_score}/100 vs {peer.total_score}/100): primary advantages in {adv_text}."
                )
            else:
                item_map = {cs.criterion_id: cs for cs in item.criterion_scores}
                deficits: List[Tuple[float, str]] = []
                for k, cs in item_map.items():
                    ts = top_map.get(k)
                    if cs.weighted_contribution is not None and ts and ts.weighted_contribution is not None:
                        gap = ts.weighted_contribution - cs.weighted_contribution
                        if gap > 0.25:
                            deficits.append((gap, f"{cs.criterion_name} (-{gap:.1f} pts)"))
                deficits.sort(key=lambda x: x[0], reverse=True)
                gap_text = ", ".join(x[1] for x in deficits[:3]) if deficits else "slightly lower overall evidence coverage or score"
                expl = (
                    f"Ranked #{item.priority_rank} behind #1 {top.crop_name} "
                    f"({item.total_score}/100 vs {top.total_score}/100): trailed on {gap_text}."
                )
            updated.append(item.model_copy(update={"rank_explanation": expl}))
        return updated

    def rank_crops(
        self,
        *,
        farm: FarmProfileSpec,
        crops: Optional[List[str]] = None,
        weights: Optional[MCDAWeightConfig] = None,
        farmer_costs_by_crop: Optional[Dict[str, List[Dict[str, Any]]]] = None,
        farmer_prices_by_crop: Optional[Dict[str, Dict[str, Any]]] = None,
        allow_scale_of_finance_estimates: bool = False,
        allow_validated_forecast: bool = False,
        preferred_market: Optional[str] = None,
        mandi_distance_km: Optional[float] = None,
        marketable_yield_pct: Optional[float] = None,
        additional_selling_cost_inr: float = 0.0,
        min_viable_area_override_ha: Optional[float] = None,
        run_sensitivity: bool = True,
        db: Optional[Session] = None,
    ) -> CropRankingResponse:
        """Runs Stage A feasibility gating followed by Stage B 7-criterion MCDA ranking and sensitivity analysis."""
        active_weights = weights or MCDAWeightConfig.for_risk_preference(farm.risk_preference.preference)
        w_map = active_weights.as_dict()
        target_crops = crops or [p.crop_name for p in self.data_service.list_supported_crops()]

        costs_lookup = {k.strip().lower(): v for k, v in (farmer_costs_by_crop or {}).items()}
        prices_lookup = {k.strip().lower(): v for k, v in (farmer_prices_by_crop or {}).items()}
        area_ha = farm.land.total_available_ha.value or 1.0
        temp_c, rain_mm, hum_pct = self._resolve_climate_for_downstream(farm)

        # Resolve baseline environmental context once for downstream suitability/yield reuse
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
            irrigation_available=farm.water.irrigation_available.value,
            water_source=farm.water.water_source,
            rainfall_mm=rain_mm,
            temperature_c=temp_c,
            humidity_pct=hum_pct,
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

        primary_candidates: List[RankedCropRecommendation] = []
        conditional_candidates: List[RankedCropRecommendation] = []
        excluded: List[ExcludedCropReport] = []

        for crop_name in target_crops:
            c_key = crop_name.strip().lower()
            farmer_costs = costs_lookup.get(c_key)
            farmer_price_obj = prices_lookup.get(c_key) or {}

            # Resolve optional verified per-ha cost for Stage A feasibility budget check
            cost_res = self.cost_service.estimate_cost(
                crop_name=crop_name,
                state=context["state"],
                district=context["district"],
                area_ha=area_ha,
                farmer_costs=farmer_costs,
                allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
                db=db,
            )
            prov = cost_res.get("data_provenance", {})
            has_usable_cost = (
                prov.get("farmer_provided_categories", 0) > 0
                or prov.get("official_benchmark_categories", 0) > 0
                or (allow_scale_of_finance_estimates and prov.get("estimated_categories", 0) > 0)
            )
            cost_per_ha = (
                float(cost_res["total_cost_per_hectare_inr"])
                if has_usable_cost and cost_res.get("total_cost_per_hectare_inr")
                else None
            )

            # STAGE A: Deterministic Agronomic & Resource Feasibility Gate
            feas = self.feasibility_engine.evaluate_crop(
                crop_name=crop_name,
                farm=farm,
                cost_per_ha_inr=cost_per_ha,
                min_viable_area_override_ha=min_viable_area_override_ha,
                allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
                db=db,
            )

            if (
                feas.status in (FeasibilityStatus.INFEASIBLE, FeasibilityStatus.INSUFFICIENT_DATA)
                or feas.region_verification == "UNVERIFIED"
            ):
                excluded.append(ExcludedCropReport(
                    crop_id=feas.crop_id,
                    crop_name=feas.crop_name,
                    feasibility_status=feas.status,
                    exclusion_reasons=feas.reasons,
                    missing_inputs=feas.missing_inputs,
                    feasibility=feas,
                ))
                continue

            # STAGE B: Reuse Phase 3 Suitability, Phase 3 Yield, and Phase 5 Financial Engine
            suit_res = self.suitability_service.evaluate_crop(feas.crop_name, context=context, db=db)
            yield_res = self.yield_service.estimate_crop_yield(
                feas.crop_name,
                db=db,
                state=context["state"],
                district=context["district"],
                taluk=farm.taluk,
                season=farm.season,
                soil_type=farm.soil_type,
                soil_ph=farm.soil_ph,
                nitrogen_kg_ha=farm.nitrogen_kg_ha,
                phosphorus_kg_ha=farm.phosphorus_kg_ha,
                potassium_kg_ha=farm.potassium_kg_ha,
                organic_carbon_pct=farm.organic_carbon_pct,
                drainage=farm.drainage,
                irrigation_available=farm.water.irrigation_available.value,
                water_source=farm.water.water_source,
                rainfall_mm=rain_mm,
                temperature_c=temp_c,
                humidity_pct=hum_pct,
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
            )
            fin_res = self.financial_service.evaluate_crop_financials(
                crop_name=feas.crop_name,
                state=context["state"],
                district=context["district"],
                taluk=farm.taluk,
                area_ha=area_ha,
                season=farm.season,
                soil_type=farm.soil_type,
                soil_ph=farm.soil_ph,
                nitrogen_kg_ha=farm.nitrogen_kg_ha,
                phosphorus_kg_ha=farm.phosphorus_kg_ha,
                potassium_kg_ha=farm.potassium_kg_ha,
                organic_carbon_pct=farm.organic_carbon_pct,
                drainage=farm.drainage,
                irrigation_available=farm.water.irrigation_available.value,
                water_source=farm.water.water_source,
                rainfall_mm=rain_mm,
                temperature_c=temp_c,
                humidity_pct=hum_pct,
                use_regional_soil_estimate=farm.use_regional_soil_estimate,
                soil_data_quality=farm.soil_data_quality.value if farm.soil_data_quality else None,
                soil_source_label=farm.soil_source,
                soil_evidence_type=farm.soil_evidence_type,
                soil_observation_date=farm.soil_observation_date,
                soil_retrieved_at=farm.soil_retrieved_at,
                soil_geographic_scope=farm.soil_geographic_scope,
                soil_confidence=farm.soil_confidence,
                soil_limitations=farm.soil_limitations,
                farmer_costs=farmer_costs,
                allow_scale_of_finance_estimates=allow_scale_of_finance_estimates,
                preferred_market=preferred_market,
                mandi_distance_km=mandi_distance_km,
                farmer_price_per_unit=farmer_price_obj.get("price"),
                farmer_price_unit=farmer_price_obj.get("unit", "quintal"),
                marketable_yield_pct=marketable_yield_pct,
                additional_selling_cost_inr=additional_selling_cost_inr,
                allow_validated_forecast=allow_validated_forecast,
                db=db,
            )
            price_info = (fin_res.get("data_provenance") or {}).get("price_source") or {"price_status": "unavailable"}

            c1 = self._score_agro_climatic(weight=w_map["agro_climatic_suitability"], suit_res=suit_res)
            c2 = self._score_water_suitability(weight=w_map["water_suitability"], feasibility=feas, suit_res=suit_res, area_ha=area_ha)
            c3 = self._score_market_opportunity(weight=w_map["market_opportunity"], price_info=price_info)
            c4 = self._score_expected_net_return(weight=w_map["expected_net_return"], fin_res=fin_res)
            c5 = self._score_cost_suitability(weight=w_map["cultivation_cost_suitability"], fin_res=fin_res, farm=farm)
            c6, risk_bd = self._score_production_and_price_risk(
                weight=w_map["production_and_price_risk"],
                yield_res=yield_res,
                fin_res=fin_res,
                price_info=price_info,
            )
            c7 = self._score_market_accessibility(
                weight=w_map["market_accessibility"],
                mandi_distance_km=mandi_distance_km,
                preferred_market=preferred_market,
                district=context["district"],
                db=db,
            )

            criteria = [c1, c2, c3, c4, c5, c6, c7]
            observed_weight = sum(c.weight for c in criteria if c.normalized_score is not None)
            observed_w_sum = sum(c.weighted_contribution for c in criteria if c.weighted_contribution is not None)
            coverage_pct = round(observed_weight * 100.0, 2)
            # Explicit score without silently attributing missing criteria as 0 or 100
            provisional_score = round(observed_w_sum / observed_weight, 4) if observed_weight > 1e-9 else None

            meets_threshold = (
                coverage_pct >= self.MIN_EVIDENCE_COVERAGE_PCT
                and feas.status == FeasibilityStatus.FEASIBLE
                and c4.normalized_score is not None
            )
            is_provisional = coverage_pct < 99.9 or feas.status != FeasibilityStatus.FEASIBLE

            # Evidence quality kept strictly separate from score
            fin_conf = fin_res.get("confidence_level", "INSUFFICIENT")
            if coverage_pct >= 85.0 and fin_conf == "HIGH" and feas.status == FeasibilityStatus.FEASIBLE:
                ev_quality = "HIGH"
            elif coverage_pct >= self.MIN_EVIDENCE_COVERAGE_PCT and fin_conf in ("HIGH", "MEDIUM"):
                ev_quality = "MEDIUM"
            elif coverage_pct >= 30.0:
                ev_quality = "LOW"
            else:
                ev_quality = "INSUFFICIENT"

            # Convert expected price to INR/tonne where compatible
            price_inr_t: Optional[float] = None
            if price_info.get("expected_price") is not None and price_info.get("price_unit"):
                try:
                    price_inr_t = price_to_inr_per_tonne(price_info["expected_price"], price_info["price_unit"])
                except UnitConversionError:
                    price_inr_t = None

            p_status = price_info.get("price_status")
            fc_limitations: List[str] = []
            if p_status == "farmer_provided":
                fc_status = "FARMER_PROVIDED"
            elif price_info.get("forecast_available"):
                fc_status = "VALIDATED_FORECAST"
            elif p_status == "observed":
                fc_status = "UNAVAILABLE_NO_PROMOTED_MODEL"
                fc_limitations.append("No validated/promoted forecast model available; financial projection relies on observed historical/latest market price.")
            else:
                fc_status = "UNAVAILABLE_INSUFFICIENT_HISTORY"
                fc_limitations.append(price_info.get("reason") or "Market price & forecast unavailable.")

            lower_price = upper_price = None
            interval = price_info.get("scenario_price_range")
            if (fc_status == "VALIDATED_FORECAST" and price_inr_t is not None
                    and price_info.get("scenario_price_basis") == "validated_forecast_interval"
                    and isinstance(interval, dict)):
                try:
                    lower = price_to_inr_per_tonne(interval["conservative"], price_info["price_unit"])
                    upper = price_to_inr_per_tonne(interval["optimistic"], price_info["price_unit"])
                    if lower <= price_inr_t <= upper:
                        lower_price, upper_price = lower, upper
                except (KeyError, TypeError, ValueError, UnitConversionError):
                    fc_limitations.append("Forecast interval could not be converted to INR/tonne.")

            fin_snap = FinancialSummarySnapshot(
                financial_status=fin_res.get("status", "incomplete_data"),
                expected_revenue_inr=fin_res.get("expected_revenue_inr"),
                cultivation_investment_inr=fin_res.get("cultivation_investment_inr"),
                included_transport_inr=fin_res.get("included_transport_inr"),
                price_market=price_info.get("market_name") or price_info.get("mandi"),
                price_commodity=price_info.get("commodity"),
                price_variety=price_info.get("variety"),
                cost_sources=fin_res.get("cost_sources") or {},
                cost_items_inr=fin_res.get("cost_items_inr") or {},
                additional_selling_expenses_inr=fin_res.get("additional_selling_expenses_inr"),
                total_costs_inr=fin_res.get("total_costs_inr"),
                cost_per_ha_inr=cost_per_ha,
                expected_net_return_inr=fin_res.get("expected_net_profit_inr"),
                expected_net_return_per_ha_inr=fin_res.get("profit_per_hectare_inr"),
                conservative_return_inr=risk_bd.conservative_return_inr,
                optimistic_return_inr=risk_bd.optimistic_return_inr,
                roi_percentage=fin_res.get("roi_percentage"),
                break_even_price_per_unit=fin_res.get("break_even_price_per_unit"),
                price_unit=fin_res.get("production_unit"),
                expected_price_inr_per_tonne=price_inr_t,
                forecast_status=fc_status,
                price_source_type=price_info.get("price_source_type"),
                price_source=price_info.get("price_source"),
                price_observation_date=str(price_info.get("observation_date") or "") or None,
                price_target_date=str(price_info.get("target_date") or "") or None,
                price_is_stale=price_info.get("is_stale"),
                price_lower_inr_per_tonne=lower_price,
                price_upper_inr_per_tonne=upper_price,
                yield_model_version=(yield_res.get("ml_yield_prediction") or {}).get("model_version"),
                cost_coverage_status=fin_res.get("cost_coverage_status"),
                cost_basis=fin_res.get("cost_basis", "A2"),
                completeness_status=fin_res.get("completeness_status"),
                yield_model_status=yield_res.get("yield_model_status"),
                forecast_model_version=price_info.get("model_version"),
                forecast_limitations=fc_limitations,
            )

            missing_all = list(dict.fromkeys(
                feas.missing_inputs
                + [c.criterion_id for c in criteria if c.normalized_score is None]
                + fin_res.get("missing_information", [])
            ))
            warnings: List[str] = []
            if coverage_pct < 100.0:
                warnings.append(
                    f"Provisional MCDA score: {coverage_pct:.1f}% of weighted criteria observed "
                    "(missing criteria were not silently set to zero or redistributed)."
                )
            if not meets_threshold:
                warnings.append(
                    f"Does not meet primary recommendation threshold (>= {self.MIN_EVIDENCE_COVERAGE_PCT:.0f}% coverage, "
                    "FEASIBLE status, and complete net return)."
                )
            if feas.status == FeasibilityStatus.CONDITIONALLY_FEASIBLE:
                warnings.extend(feas.reasons)
            warnings.extend(fc_limitations)

            tier = "PRIMARY_RANKED" if feas.status == FeasibilityStatus.FEASIBLE else "CONDITIONAL_RANKED"
            rec_item = RankedCropRecommendation(
                crop_id=feas.crop_id,
                crop_name=feas.crop_name,
                canonical_market_name=fin_res.get("canonical_market_name") or feas.crop_name,
                feasibility_status=feas.status,
                recommendation_tier=tier,
                priority_rank=1,  # Assigned deterministically after sorting
                total_score=provisional_score,
                observed_weighted_sum=round(observed_w_sum, 4),
                evidence_coverage_pct=coverage_pct,
                meets_evidence_threshold=meets_threshold,
                is_provisional=is_provisional,
                evidence_quality=ev_quality,
                criterion_scores=criteria,
                financial_summary=fin_snap,
                risk_assessment=risk_bd,
                feasibility=feas,
                reasons=[c.explanation for c in criteria if c.normalized_score is not None],
                risks=risk_bd.risks,
                missing_inputs=missing_all,
                qualification_warnings=list(dict.fromkeys(warnings)),
                rank_explanation="",
                data_provenance={
                    "feasibility": feas.data_provenance,
                    "financial": fin_res.get("data_provenance", {}),
                },
                algorithm_version=self.ALGORITHM_VERSION,
            )
            if tier == "PRIMARY_RANKED":
                primary_candidates.append(rec_item)
            else:
                conditional_candidates.append(rec_item)

        def sort_and_assign_ranks(items: List[RankedCropRecommendation]) -> List[RankedCropRecommendation]:
            items.sort(
                key=lambda x: (
                    not x.meets_evidence_threshold,
                    -(x.total_score if x.total_score is not None else -1.0),
                    -x.evidence_coverage_pct,
                    -(next((c.normalized_score or -1.0 for c in x.criterion_scores if c.criterion_id == "agro_climatic_suitability"), -1.0)),
                    x.crop_id,
                )
            )
            ranked = [item.model_copy(update={"priority_rank": idx}) for idx, item in enumerate(items, start=1)]
            return self._build_rank_explanations(ranked)

        primary_ranked = sort_and_assign_ranks(primary_candidates)
        conditional_ranked = sort_and_assign_ranks(conditional_candidates)

        # Recommend top primary threshold-meeting crop, or report cautiously if only conditional/low-evidence options exist
        recommended_id: Optional[str] = None
        if primary_ranked and primary_ranked[0].meets_evidence_threshold:
            top = primary_ranked[0]
            recommended_id = top.crop_id
            summary = (
                f"Top primary recommendation: {top.crop_name} (score {top.total_score:.1f}/100, "
                f"{top.evidence_coverage_pct:.1f}% criteria coverage, {top.evidence_quality} evidence)."
            )
        elif primary_ranked:
            top = primary_ranked[0]
            summary = (
                f"No primary candidate met the {self.MIN_EVIDENCE_COVERAGE_PCT:.0f}% evidence threshold with complete net return; "
                f"highest provisional FEASIBLE candidate is {top.crop_name} ({top.total_score}/100 at {top.evidence_coverage_pct:.1f}% coverage)."
            )
        elif conditional_ranked:
            top_c = conditional_ranked[0]
            summary = (
                f"No unconditionally FEASIBLE crops; top conditionally feasible option is {top_c.crop_name} "
                f"({top_c.total_score}/100, {top_c.evidence_coverage_pct:.1f}% coverage) subject to management/data conditions."
            )
        else:
            summary = "No crops passed feasibility gating; all candidates were excluded due to hard constraints or insufficient data."

        sensitivity_pool = primary_ranked if primary_ranked else conditional_ranked
        sensitivity = analyze_rank_sensitivity(sensitivity_pool, active_weights) if run_sensitivity else None

        return CropRankingResponse(
            ranking_engine_version=self.ALGORITHM_VERSION,
            weight_configuration=active_weights,
            farm_context={
                "state": context["state"],
                "district": context["district"],
                "season": context.get("season"),
                "area_ha": area_ha,
                "risk_preference": farm.risk_preference.preference.value,
                "allow_validated_forecast": allow_validated_forecast,
            },
            primary_ranked_crops=primary_ranked,
            conditional_ranked_crops=conditional_ranked,
            excluded_crops=excluded,
            recommended_crop_id=recommended_id,
            recommendation_summary=summary,
            double_counting_safeguards=[
                "Agro-climatic suitability excludes CropSuitabilityService 'water_availability' so Criterion 2 scores water separately.",
                "Expected net return (INR/ha) captures revenue minus total costs once; Market opportunity uses non-profit price trend & historical band position.",
                "Cultivation cost suitability measures verified budget affordability utilization (or stays MISSING when unconfigured) rather than duplicating revenue via BCR.",
            ],
            sensitivity_analysis=sensitivity,
        )


mcda_crop_ranking_engine = MCDACropRankingEngine()
