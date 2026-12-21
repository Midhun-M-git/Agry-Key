"""Strongly Typed Models for Phase 2 Milestone 3: MCDA Crop Ranking & Sensitivity Analysis."""

from enum import Enum
import math
from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.intelligence.decision.models import (
    CropFeasibilityResult,
    FeasibilityStatus,
    RiskPreferenceLevel,
)

MCDA_ALGORITHM_VERSION = "mcda-ranking-v1.0"
PROVISIONAL_WEIGHTS_VERSION = "mcda-weights-v1.0-provisional"
MIN_PRIMARY_EVIDENCE_COVERAGE_PCT = 65.0

CRITERION_KEYS = (
    "agro_climatic_suitability",
    "water_suitability",
    "market_opportunity",
    "expected_net_return",
    "cultivation_cost_suitability",
    "production_and_price_risk",
    "market_accessibility",
)


class CriterionEvidenceStatus(str, Enum):
    """Granular evidence status per MCDA criterion (missing never coerced to zero)."""

    OBSERVED = "OBSERVED"
    PARTIAL = "PARTIAL"
    ESTIMATED = "ESTIMATED"
    MISSING = "MISSING"
    UNAVAILABLE_UNIT_MISMATCH = "UNAVAILABLE_UNIT_MISMATCH"


class MCDAWeightConfig(BaseModel):
    """Configurable, versioned provisional weights for the 7 MCDA criteria."""

    model_config = ConfigDict(frozen=True)

    weights_version: str = PROVISIONAL_WEIGHTS_VERSION
    is_provisional: bool = True
    provisional_notice: str = (
        "Provisional v1.0 MCDA weights; validated by sum-to-1.0 and sensitivity analysis, "
        "not claimed to be universally optimal across farms."
    )

    agro_climatic_suitability: float = Field(default=0.25, ge=0.0, le=1.0)
    water_suitability: float = Field(default=0.15, ge=0.0, le=1.0)
    market_opportunity: float = Field(default=0.15, ge=0.0, le=1.0)
    expected_net_return: float = Field(default=0.20, ge=0.0, le=1.0)
    cultivation_cost_suitability: float = Field(default=0.10, ge=0.0, le=1.0)
    production_and_price_risk: float = Field(default=0.10, ge=0.0, le=1.0)
    market_accessibility: float = Field(default=0.05, ge=0.0, le=1.0)

    @model_validator(mode="after")
    def validate_weights_sum_to_one(self) -> "MCDAWeightConfig":
        vals = [
            self.agro_climatic_suitability,
            self.water_suitability,
            self.market_opportunity,
            self.expected_net_return,
            self.cultivation_cost_suitability,
            self.production_and_price_risk,
            self.market_accessibility,
        ]
        for v in vals:
            if not math.isfinite(v):
                raise ValueError("All MCDA weights must be finite numbers.")
        total = sum(vals)
        if abs(total - 1.0) > 1e-4:
            raise ValueError(f"MCDA criterion weights must sum to 1.0 (got {total:.6f}).")
        return self

    def as_dict(self) -> Dict[str, float]:
        return {
            "agro_climatic_suitability": self.agro_climatic_suitability,
            "water_suitability": self.water_suitability,
            "market_opportunity": self.market_opportunity,
            "expected_net_return": self.expected_net_return,
            "cultivation_cost_suitability": self.cultivation_cost_suitability,
            "production_and_price_risk": self.production_and_price_risk,
            "market_accessibility": self.market_accessibility,
        }

    @classmethod
    def normalized_from(
        cls,
        raw_weights: Dict[str, float],
        *,
        weights_version: str = "mcda-weights-custom-normalized",
    ) -> "MCDAWeightConfig":
        """Normalizes arbitrary non-negative finite weights to sum cleanly to 1.0."""
        cleaned: Dict[str, float] = {}
        for k in CRITERION_KEYS:
            v = float(raw_weights.get(k, 0.0))
            if not math.isfinite(v) or v < 0.0:
                raise ValueError(f"Weight for '{k}' must be finite and non-negative, got {v}.")
            cleaned[k] = v
        total = sum(cleaned.values())
        if total <= 0.0:
            raise ValueError("Sum of positive weights must be greater than zero.")
        scaled = {k: round(v / total, 6) for k, v in cleaned.items()}
        # Correct tiny floating-point rounding drift on largest weight
        drift = round(1.0 - sum(scaled.values()), 6)
        if drift != 0.0:
            max_k = max(scaled, key=lambda key: scaled[key])
            scaled[max_k] = round(scaled[max_k] + drift, 6)
        return cls(weights_version=weights_version, **scaled)

    @classmethod
    def for_risk_preference(cls, preference: RiskPreferenceLevel) -> "MCDAWeightConfig":
        """Returns controlled weight shifts reflecting farmer risk preference without replacing provenance."""
        base = cls()
        if preference == RiskPreferenceLevel.CONSERVATIVE:
            return cls.normalized_from(
                {
                    "agro_climatic_suitability": base.agro_climatic_suitability + 0.05,
                    "water_suitability": base.water_suitability + 0.03,
                    "market_opportunity": base.market_opportunity - 0.03,
                    "expected_net_return": base.expected_net_return - 0.08,
                    "cultivation_cost_suitability": base.cultivation_cost_suitability + 0.02,
                    "production_and_price_risk": base.production_and_price_risk + 0.06,
                    "market_accessibility": base.market_accessibility,
                },
                weights_version=f"{PROVISIONAL_WEIGHTS_VERSION}-conservative",
            )
        if preference == RiskPreferenceLevel.AGGRESSIVE:
            return cls.normalized_from(
                {
                    "agro_climatic_suitability": base.agro_climatic_suitability - 0.03,
                    "water_suitability": base.water_suitability - 0.02,
                    "market_opportunity": base.market_opportunity + 0.05,
                    "expected_net_return": base.expected_net_return + 0.08,
                    "cultivation_cost_suitability": base.cultivation_cost_suitability - 0.02,
                    "production_and_price_risk": base.production_and_price_risk - 0.05,
                    "market_accessibility": base.market_accessibility,
                },
                weights_version=f"{PROVISIONAL_WEIGHTS_VERSION}-aggressive",
            )
        return base


class CriterionScoreItem(BaseModel):
    """Full audit trail for one MCDA criterion score on a candidate crop."""

    model_config = ConfigDict(frozen=True)

    criterion_id: str
    criterion_name: str
    direction: Literal["higher_is_better", "lower_risk_higher_score"]
    weight: float = Field(ge=0.0, le=1.0)
    raw_value: Optional[Any] = None
    raw_unit: Optional[str] = None
    normalized_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    weighted_contribution: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    evidence_status: CriterionEvidenceStatus
    source_provenance: Optional[str] = None
    missing_data_reason: Optional[str] = None
    normalization_formula: str
    explanation: str


class FinancialSummarySnapshot(BaseModel):
    """Canonical financial outputs reused from FinancialDecisionService."""

    model_config = ConfigDict(frozen=True)

    financial_status: str
    expected_revenue_inr: Optional[float] = None
    cultivation_investment_inr: Optional[float] = None
    included_transport_inr: Optional[float] = None
    price_market: Optional[str] = None
    price_commodity: Optional[str] = None
    price_variety: Optional[str] = None
    cost_sources: dict[str, str] = Field(default_factory=dict)
    cost_items_inr: dict[str, Optional[float]] = Field(default_factory=dict)
    additional_selling_expenses_inr: Optional[float] = None
    total_costs_inr: Optional[float] = None
    cost_per_ha_inr: Optional[float] = None
    expected_net_return_inr: Optional[float] = None
    expected_net_return_per_ha_inr: Optional[float] = None
    conservative_return_inr: Optional[float] = None
    optimistic_return_inr: Optional[float] = None
    roi_percentage: Optional[float] = None
    break_even_price_per_unit: Optional[float] = None
    price_unit: Optional[str] = None
    expected_price_inr_per_tonne: Optional[float] = None
    forecast_status: str
    price_source_type: Optional[str] = None
    price_source: Optional[str] = None
    price_observation_date: Optional[str] = None
    price_target_date: Optional[str] = None
    price_is_stale: Optional[bool] = None
    price_lower_inr_per_tonne: Optional[float] = None
    price_upper_inr_per_tonne: Optional[float] = None
    yield_model_version: Optional[str] = None
    cost_coverage_status: Optional[str] = None
    cost_basis: Optional[str] = "A2"
    completeness_status: Optional[str] = None
    yield_model_status: Optional[str] = None
    forecast_model_version: Optional[str] = None
    forecast_limitations: List[str] = Field(default_factory=list)


class RiskAssessmentBreakdown(BaseModel):
    """Scenario spread & uncertainty breakdown (explicitly NOT probability of crop failure)."""

    model_config = ConfigDict(frozen=True)

    expected_return_inr: Optional[float] = None
    conservative_return_inr: Optional[float] = None
    optimistic_return_inr: Optional[float] = None
    downside_spread_inr: Optional[float] = None
    yield_range_t_ha: Optional[Dict[str, float]] = None
    price_volatility_cv_pct: Optional[float] = None
    forecast_interval_width_pct: Optional[float] = None
    cost_uncertainty_note: Optional[str] = None
    risk_safety_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    risks: List[str] = Field(default_factory=list)
    disclaimer: str = (
        "Heuristic MCDA stability score based on observed price dispersion, yield range, and downside scenario checks — "
        "NOT a probability of crop failure or statistical confidence guarantee."
    )


class RankedCropRecommendation(BaseModel):
    """Ranked crop output with explainability, provenance, and missing-data qualification."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    canonical_market_name: str
    feasibility_status: FeasibilityStatus
    recommendation_tier: Literal["PRIMARY_RANKED", "CONDITIONAL_RANKED"]
    priority_rank: int = Field(ge=1)

    # Composite MCDA outputs: never silently fill missing criteria weights
    total_score: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    observed_weighted_sum: float = Field(ge=0.0, le=100.0)
    evidence_coverage_pct: float = Field(ge=0.0, le=100.0)
    meets_evidence_threshold: bool
    is_provisional: bool

    evidence_quality: Literal["HIGH", "MEDIUM", "LOW", "INSUFFICIENT"]
    criterion_scores: List[CriterionScoreItem]
    financial_summary: FinancialSummarySnapshot
    risk_assessment: RiskAssessmentBreakdown
    feasibility: CropFeasibilityResult

    reasons: List[str] = Field(default_factory=list)
    risks: List[str] = Field(default_factory=list)
    missing_inputs: List[str] = Field(default_factory=list)
    qualification_warnings: List[str] = Field(default_factory=list)
    rank_explanation: str
    data_provenance: Dict[str, Any] = Field(default_factory=dict)
    algorithm_version: str = MCDA_ALGORITHM_VERSION


class ExcludedCropReport(BaseModel):
    """Crops excluded from ranking because of hard infeasibility or insufficient agronomic evidence."""

    model_config = ConfigDict(frozen=True)

    crop_id: str
    crop_name: str
    feasibility_status: FeasibilityStatus
    exclusion_reasons: List[str]
    missing_inputs: List[str] = Field(default_factory=list)
    feasibility: CropFeasibilityResult


class SensitivityScenarioResult(BaseModel):
    """Result of one weight perturbation or priority scenario."""

    model_config = ConfigDict(frozen=True)

    scenario_name: str
    description: str
    weights: Dict[str, float]
    ranked_crop_ids: List[str]
    scores_by_crop: Dict[str, Optional[float]]
    top_crop_id: Optional[str] = None
    rank_changes_from_baseline: Dict[str, int] = Field(default_factory=dict)


class SensitivityAnalysisReport(BaseModel):
    """Weight sensitivity & rank stability report clearly separated from forecast statistical confidence."""

    model_config = ConfigDict(frozen=True)

    baseline_top_crop_id: Optional[str] = None
    scenario_count: int = Field(ge=0)
    scenarios: List[SensitivityScenarioResult] = Field(default_factory=list)
    top_ranked_crop_frequency: Dict[str, int] = Field(default_factory=dict)
    top_rank_stability_ratio: Optional[float] = Field(default=None, ge=0.0, le=1.0)
    rank_stability_label: Literal["HIGH", "MODERATE", "LOW", "NOT_APPLICABLE"]
    score_variation_by_crop: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    driver_criteria_for_rank_changes: List[str] = Field(default_factory=list)
    methodology_note: str = (
        "Weight sensitivity tests how MCDA preference priority shifts change crop ordering across fixed data inputs. "
        "Rank stability does NOT imply statistical forecast confidence."
    )


class CropRankingResponse(BaseModel):
    """Complete structured response from MCDA Crop Ranking Engine."""

    model_config = ConfigDict(frozen=True)

    ranking_engine_version: str = MCDA_ALGORITHM_VERSION
    weight_configuration: MCDAWeightConfig
    minimum_evidence_threshold_pct: float = MIN_PRIMARY_EVIDENCE_COVERAGE_PCT
    minimum_evidence_justification: str = (
        "Configurable provisional heuristic (default >= 65% of weighted MCDA criteria observed alongside primary "
        "agronomic feasibility and verified net return — not an empirically calibrated statistical cutoff) used to "
        "prevent incomplete single-metric candidates from taking primary rank #1."
    )

    farm_context: Dict[str, Any]
    primary_ranked_crops: List[RankedCropRecommendation] = Field(default_factory=list)
    conditional_ranked_crops: List[RankedCropRecommendation] = Field(default_factory=list)
    excluded_crops: List[ExcludedCropReport] = Field(default_factory=list)
    recommended_crop_id: Optional[str] = None
    recommendation_summary: str

    double_counting_safeguards: List[str] = Field(default_factory=list)
    sensitivity_analysis: Optional[SensitivityAnalysisReport] = None
    disclaimer: str = (
        "MCDA rankings combine agro-climatic evidence and scenario financials using provisional weights. "
        "Incomplete or conditional scores carry uncertainty warnings and do not guarantee farm profitability."
    )
