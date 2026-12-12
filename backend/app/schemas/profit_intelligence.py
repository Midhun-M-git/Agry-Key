"""Pydantic schemas for the Profit Intelligence API."""

import json
from datetime import date
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator


class ProfitPredictRequest(BaseModel):
    """Farm-scoped profit prediction request.

    Geography fields are optional overrides; when omitted the authenticated
    farmer profile supplies them (with the same consistency guards as the crop
    endpoints). Plot area is taken from the selected plot unless farm_area is
    supplied explicitly.
    """

    state: Optional[str] = Field(default=None, max_length=80)
    district: Optional[str] = Field(default=None, max_length=80)
    taluk: Optional[str] = Field(default=None, max_length=80)
    village: Optional[str] = Field(default=None, max_length=80)
    block: Optional[str] = Field(default=None, max_length=80)
    panchayat: Optional[str] = Field(default=None, max_length=80)
    geo_id: Optional[str] = Field(default=None, max_length=64)
    latitude: Optional[float] = Field(default=None, ge=-90.0, le=90.0)
    longitude: Optional[float] = Field(default=None, ge=-180.0, le=180.0)
    plot_id: Optional[int] = Field(default=None, gt=0)
    farm_area: Optional[float] = Field(default=None, gt=0.0, le=25000.0)
    area_unit: str = Field(default="acres", pattern="^(acres?|hectares?|ha)$")
    season: Optional[str] = Field(default=None, max_length=40)
    crops: Optional[List[str]] = Field(default=None, max_length=50)
    excluded_crops: Optional[List[str]] = Field(default=None, max_length=50)
    planting_date: Optional[date] = None
    budget_inr: Optional[float] = Field(default=None, ge=0.0, le=1e10)
    risk_tolerance: Optional[str] = Field(default=None, pattern="^(LOW|MEDIUM|HIGH)$")
    preferred_market: Optional[str] = Field(default=None, max_length=100)
    mandi_distance_km: Optional[float] = Field(default=None, ge=0.0, le=2000.0)
    farmer_costs_by_crop: Optional[Dict[str, List[Dict[str, Any]]]] = None
    farmer_prices_by_crop: Optional[Dict[str, Dict[str, Any]]] = None
    marketable_yield_pct: Optional[float] = Field(default=None, gt=0.0, le=100.0)
    additional_selling_cost_inr: float = Field(default=0.0, ge=0.0, le=10000000.0)
    # Optional per-crop post-harvest selling expenses (INR); crops without an
    # entry fall back to additional_selling_cost_inr.
    selling_costs_by_crop: Optional[Dict[str, float]] = Field(default=None)
    allow_scale_of_finance_estimates: bool = False
    allow_validated_forecast: bool = False
    use_regional_soil_estimate: bool = True
    share_regional_intention: bool = False
    intended_crop: Optional[str] = Field(default=None, max_length=120)

    @field_validator("selling_costs_by_crop")
    @classmethod
    def _validate_selling_costs(cls, v):
        if v is None:
            return v
        for crop, amount in v.items():
            if not isinstance(amount, (int, float)) or amount < 0 or amount > 1e7:
                raise ValueError(
                    f"selling_costs_by_crop['{crop}'] must be a number between 0 and 10,000,000."
                )
        return v


class FarmerCropOutcomeRequest(BaseModel):
    """Farmer-recorded actual outcome for a crop (optionally linked to a
    stored prediction for predicted-vs-actual comparison)."""

    prediction_id: Optional[int] = Field(default=None, gt=0)
    crop_name: str = Field(..., min_length=1, max_length=120)
    plot_id: Optional[int] = Field(default=None, gt=0)
    actuals: Dict[str, Any]

    @field_validator("actuals")
    @classmethod
    def _validate_actuals_size(cls, v):
        if not isinstance(v, dict):
            raise ValueError("actuals must be an object.")
        if len(v) > 64:
            raise ValueError("actuals may contain at most 64 fields.")
        serialized = json.dumps(v, default=str)
        if len(serialized) > 20000:
            raise ValueError("actuals payload exceeds 20KB.")
        return v
