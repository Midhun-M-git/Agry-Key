"""Pydantic schemas for Phase 5 Integrated Financial Decision Engine."""

from typing import Any, Dict, List, Literal, Optional
from pydantic import BaseModel, Field, model_validator

from app.schemas.crops import FarmerCostItemInput


class SoilInfoInput(BaseModel):
    soil_type: Optional[str] = Field(default=None, max_length=50)
    soil_ph: Optional[float] = Field(default=None, ge=0.0, le=14.0)
    nitrogen_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    phosphorus_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=1000.0)
    potassium_kg_ha: Optional[float] = Field(default=None, ge=0.0, le=3000.0)
    organic_carbon_pct: Optional[float] = Field(default=None, ge=0.0, le=15.0)
    drainage: Optional[str] = Field(default=None, max_length=40)
    use_regional_soil_estimate: bool = False


class WaterWeatherInput(BaseModel):
    irrigation_available: Optional[bool] = None
    water_source: Optional[str] = Field(default=None, max_length=50)
    rainfall_mm: Optional[float] = Field(default=None, ge=0.0, le=10000.0)
    temperature_c: Optional[float] = Field(default=None, ge=-10.0, le=60.0)
    humidity_pct: Optional[float] = Field(default=None, ge=0.0, le=100.0)


class FarmerPriceOverrideInput(BaseModel):
    price: float = Field(..., gt=0.0, le=10000000.0)
    unit: str = Field(default="quintal", min_length=1, max_length=24)


class CropComparisonRequest(BaseModel):
    state: str = Field(default="Kerala", min_length=1, max_length=80)
    district: str = Field(default="Palakkad", min_length=1, max_length=80)
    taluk: Optional[str] = Field(default=None, max_length=80)
    farm_area: float = Field(..., gt=0.0, le=25000.0)
    area_unit: Literal["acres", "acre", "hectares", "hectare", "ha"] = "acres"
    season: Optional[str] = Field(default=None, max_length=40)
    crops: Optional[List[str]] = None
    soil_info: Optional[SoilInfoInput] = None
    water_availability: Optional[WaterWeatherInput] = None
    farmer_costs_by_crop: Optional[Dict[str, List[FarmerCostItemInput]]] = None
    farmer_prices_by_crop: Optional[Dict[str, FarmerPriceOverrideInput]] = None
    allow_scale_of_finance_estimates: bool = False
    preferred_market: Optional[str] = Field(default=None, max_length=100)
    mandi_distance_km: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    marketable_yield_pct: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    additional_selling_cost_inr: float = Field(default=0.0, ge=0.0, le=10000000.0)
    # Optional per-crop selling expenses (INR); falls back to
    # additional_selling_cost_inr when a crop has no entry.
    additional_selling_costs_by_crop: Optional[Dict[str, float]] = None
    allow_validated_forecast: bool = False

    @model_validator(mode="after")
    def validate_area_limits(self):
        if self.area_unit in ("hectares", "hectare", "ha") and self.farm_area > 10000.0:
            raise ValueError("farm_area in hectares cannot exceed 10,000 ha.")
        return self


class FinancialScenarioItem(BaseModel):
    yield_tonnes: float
    marketable_quantity: float
    price_per_unit: float
    expected_revenue_inr: float
    total_costs_inr: float
    net_profit_inr: float
    roi_percentage: Optional[float] = None
    roi_on_cultivation_investment_percentage: Optional[float] = None


class CropFinancialEvaluationSchema(BaseModel):
    crop_name: str
    crop_id: str
    canonical_market_name: Optional[str] = None
    status: str
    financial_rank: Optional[int] = None
    suitability_score: float = Field(..., ge=0.0, le=100.0)
    suitability_grade: str
    suitability_confidence: Optional[str] = None
    expected_yield_t_ha: Optional[float] = None
    expected_production_tonnes: Optional[float] = None
    yield_unit: Optional[str] = None
    marketable_yield_pct: Optional[float] = None
    marketable_yield_source: Optional[str] = None
    marketable_production_in_price_unit: Optional[float] = None
    production_unit: Optional[str] = None
    market_price: Optional[Dict[str, Any]] = None
    expected_revenue_inr: Optional[float] = None
    cultivation_investment_inr: Optional[float] = None
    additional_selling_expenses_inr: Optional[float] = None
    selling_expense_notes: List[str] = Field(default_factory=list)
    transport_included_in_cultivation: bool = False
    total_costs_inr: Optional[float] = None
    expected_net_profit_inr: Optional[float] = None
    profit_per_acre_inr: Optional[float] = None
    profit_per_hectare_inr: Optional[float] = None
    roi_percentage: Optional[float] = None
    roi_on_cultivation_investment_percentage: Optional[float] = None
    cost_coverage_status: Optional[str] = None
    cost_coverage: Optional[Dict[str, Any]] = None
    environmental_input_provenance: Optional[Dict[str, Any]] = None
    break_even_price_per_unit: Optional[float] = None
    scenarios_status: str
    scenarios: Optional[Dict[str, FinancialScenarioItem]] = None
    official_scale_of_finance_reference: Optional[Dict[str, Any]] = None
    confidence_level: str
    risk_factors: List[str]
    missing_information: List[str]
    data_provenance: Dict[str, Any]
    assumptions: List[str]
    explanation: str
    disclaimer: str


class CropComparisonResponse(BaseModel):
    state: str
    district: str
    farm_area: Dict[str, float]
    season: Optional[str] = None
    preferred_market: Optional[str] = None
    complete_count: int
    incomplete_count: int
    recommended_option: Optional[Dict[str, Any]] = None
    recommendation_summary: str
    ranked_crops: List[CropFinancialEvaluationSchema]
    incomplete_or_excluded_crops: List[CropFinancialEvaluationSchema]
    disclaimer: str

