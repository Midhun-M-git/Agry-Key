"""Pydantic schemas for Phase 3 Crop Suitability and Regional Yield Estimation APIs."""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, model_validator
from app.schemas.crop_advice import CropAdviceAvailability


class EvidenceSourceSchema(BaseModel):
    source_id: str
    name: str
    url: str = ""


class FactorScoreSchema(BaseModel):
    score: float = Field(..., ge=0.0, le=100.0)
    weight: float = Field(..., ge=0.0, le=1.0)
    is_missing: bool
    status: str
    notes: str


class CropSuitabilityAssessmentSchema(BaseModel):
    crop_id: str
    crop_name: str
    canonical_market_name: Optional[str] = None
    category: Optional[str] = None
    status: str
    suitability_score: float = Field(..., ge=0.0, le=100.0)
    suitability_grade: str
    confidence_level: str
    evidence_coverage_pct: float = Field(..., ge=0.0, le=100.0)
    factor_scores: Dict[str, FactorScoreSchema]
    missing_inputs: List[str]
    positive_factors: List[str]
    negative_factors: List[str]
    area_advisory: Optional[str] = None
    explanation: str
    evidence_sources: List[EvidenceSourceSchema]
    price_available: bool = False
    advice_available: bool = True
    advice_unavailable_reason: Optional[str] = None


class CropSuitabilityResponse(BaseModel):
    state: str
    district: str
    taluk: Optional[str] = None
    season: Optional[str] = None
    weights_used: Dict[str, float]
    resolved_context: Dict[str, Any]
    input_provenance: Dict[str, str]
    assessments: List[CropSuitabilityAssessmentSchema]
    price_only_crops: List[CropAdviceAvailability] = Field(default_factory=list)


class YieldEstimationRequest(BaseModel):
    crop_name: str = Field(..., min_length=1, max_length=100)
    state: Optional[str] = Field(default=None, min_length=1, max_length=80)
    district: Optional[str] = Field(default=None, min_length=1, max_length=80)
    taluk: Optional[str] = Field(default=None, max_length=80)
    season: Optional[str] = Field(default=None, max_length=40)
    soil_type: Optional[str] = Field(default=None, max_length=50)
    soil_ph: Optional[float] = Field(default=None, ge=0.0, le=14.0)
    nitrogen_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    phosphorus_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    potassium_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=3000.0)
    organic_carbon_pct: Optional[float] = Field(default=None, ge=0.0, le=15.0)
    drainage: Optional[str] = Field(default=None, max_length=40)
    irrigation_available: Optional[bool] = None
    water_source: Optional[str] = Field(default=None, max_length=50)
    rainfall_mm: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    temperature_c: Optional[float] = Field(default=None, ge=-10.0, le=60.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)
    area_ha: Optional[float] = Field(default=None, gt=0.0, le=10000.0)
    area_acres: Optional[float] = Field(default=None, gt=0.0, le=25000.0)
    farmer_profile_id: Optional[int] = Field(default=None, gt=0)
    plot_id: Optional[int] = Field(default=None, gt=0)
    block: Optional[str] = Field(default=None, max_length=80)
    panchayat: Optional[str] = Field(default=None, max_length=80)
    village: Optional[str] = Field(default=None, max_length=80)
    geo_id: Optional[str] = Field(default=None, max_length=64)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    use_regional_soil_estimate: bool = False
    allow_remote_soilgrids: bool = False


class YieldRangeSchema(BaseModel):
    min: float = Field(..., ge=0.0)
    expected: float = Field(..., ge=0.0)
    max: float = Field(..., ge=0.0)


class BaselineYieldSchema(BaseModel):
    min: float = Field(..., ge=0.0)
    point: float = Field(..., ge=0.0)
    max: float = Field(..., ge=0.0)
    source_type: str
    sufficiency: str
    notes: str


class AdjustmentFactorSchema(BaseModel):
    factor: str
    multiplier: float
    is_observed: bool
    factor_score: Optional[float] = None
    reason: str


class YieldEstimationResponse(BaseModel):
    crop_name: str
    crop_id: str
    state: str
    district: str
    status: str
    suitability_score: Optional[float] = None
    baseline_yield_per_ha: Optional[BaselineYieldSchema] = None
    expected_yield_range: Optional[YieldRangeSchema] = None
    yield_unit: str
    total_expected_production: Optional[YieldRangeSchema] = None
    total_production_unit: str
    cultivation_area_ha: Optional[float] = None
    adjustment_factors: List[AdjustmentFactorSchema]
    combined_adjustment_multiplier: Optional[float] = None
    confidence_level: str
    evidence_sources: List[EvidenceSourceSchema]
    missing_inputs: List[str]
    limiting_factors: List[str]
    soil_provenance: Optional[Dict[str, Any]] = None
    price_available: bool = False
    advice_available: bool = True
    advice_unavailable_reason: Optional[str] = None
    explanation: str
    disclaimer: str


class CropCatalogItemSchema(BaseModel):
    crop_id: str
    crop_name: str
    canonical_market_name: str
    category: str
    preferred_soils: List[str]
    ph_optimal: List[float]
    suitable_seasons: List[str]
    irrigation_essential: bool
    baseline_yield_min_t_ha: Optional[float] = None
    baseline_yield_point_t_ha: Optional[float] = None
    baseline_yield_max_t_ha: Optional[float] = None
    yield_data_sufficiency: str
    yield_notes: str
    source_citations: List[str]


class CropCatalogResponse(BaseModel):
    region_focus: str
    crops: List[CropCatalogItemSchema]
    data_sources: List[Dict[str, Any]]
    price_only_crops: List[CropAdviceAvailability] = Field(default_factory=list)


class FarmerCostItemInput(BaseModel):
    person_days_per_acre: Optional[float] = Field(default=None, gt=0, allow_inf_nan=False)

    category: str = Field(..., min_length=1, max_length=60)
    amount: Optional[float] = Field(default=None, ge=0.0, le=100000000.0)
    unit: str = Field(default="INR/acre", max_length=24)
    notes: Optional[str] = Field(default=None, max_length=120)
    # Explicit attestation that this category does not apply to the crop/cycle.
    # When true (or applicable=false), amount is ignored and the category is
    # accounted as NOT_APPLICABLE rather than MISSING or ₹0.
    not_applicable: bool = False
    applicable: Optional[bool] = None

    @model_validator(mode="after")
    def require_amount(self):
        if self.amount is None and not self.not_applicable and self.applicable is not False:
            raise ValueError("An applicable farmer cost requires an amount")
        return self


class CultivationCostRequest(BaseModel):
    crop_name: str = Field(..., min_length=1, max_length=100)
    state: str = Field(default="Kerala", min_length=1, max_length=80)
    district: str = Field(default="Palakkad", min_length=1, max_length=80)
    area_acres: Optional[float] = Field(default=None, gt=0.0, le=25000.0)
    area_ha: Optional[float] = Field(default=None, gt=0.0, le=10000.0)
    farmer_costs: Optional[List[FarmerCostItemInput]] = None
    mandi_distance_km: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    expected_yield_t_ha: Optional[float] = Field(default=None, ge=0.0, le=500.0)
    allow_scale_of_finance_estimates: bool = False
    scale_variant_multiplier: float = Field(default=1.0, ge=0.2, le=3.0)


class CostCategoryItemSchema(BaseModel):
    category: str
    label: str
    status: str
    cost_per_acre_inr: Optional[float] = None
    cost_per_hectare_inr: Optional[float] = None
    total_cost_inr: Optional[float] = None
    metadata: Optional[Dict[str, Any]] = None


class CultivationAreaSchema(BaseModel):
    acres: Optional[float] = None
    hectares: Optional[float] = None


class CultivationCostResponse(BaseModel):
    crop_name: str
    crop_id: str
    state: str
    district: str
    status: str
    cultivation_area: CultivationAreaSchema
    expense_breakdown: List[CostCategoryItemSchema]
    farmer_provided_costs: List[CostCategoryItemSchema]
    official_benchmark_costs: List[CostCategoryItemSchema]
    estimated_costs: List[CostCategoryItemSchema]
    missing_expense_categories: List[str]
    total_cost_per_acre_inr: float = Field(..., ge=0.0)
    total_cost_per_hectare_inr: float = Field(..., ge=0.0)
    total_investment_inr: Optional[float] = Field(default=None, ge=0.0)
    official_scale_of_finance_reference: Optional[Dict[str, Any]] = None
    data_provenance: Dict[str, Any]
    confidence_level: str
    missing_information: List[str]
    explanation: str
    disclaimer: str
    price_available: bool = False
    advice_available: bool = True
    advice_unavailable_reason: Optional[str] = None

