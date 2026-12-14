"""Pydantic schemas for the Profit Intelligence API."""

import json
import math
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Tuple

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.intelligence.constants import DataQuality
from app.intelligence.decision.models import MissingDataStatus, ProvenanceObservation
from app.intelligence.decision.units import (
    UnitConversionError,
    area_to_hectares,
    mass_to_tonnes,
    price_to_inr_per_tonne,
)


def _not_provided_obs(unit: str) -> ProvenanceObservation[float]:
    return ProvenanceObservation(
        value=None,
        unit=unit,
        source="Farmer outcome capture (not provided)",
        source_id="FARMER_PROVIDED",
        data_quality=DataQuality.FARMER_PROVIDED,
        missing_status=MissingDataStatus.NOT_PROVIDED,
    )


class CropOutcomeActuals(BaseModel):
    """Typed farmer-reported crop outcome with canonical units and provenance.

    Capture-only telemetry: weight/model recalibration is a separate,
    human-reviewed validation step and is never triggered automatically.
    """

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    actual_yield_t_ha: ProvenanceObservation[float] = Field(
        default_factory=lambda: _not_provided_obs("t/ha")
    )
    actual_realised_price_inr_per_tonne: ProvenanceObservation[float] = Field(
        default_factory=lambda: _not_provided_obs("INR/t")
    )
    actual_cost_inr: ProvenanceObservation[float] = Field(
        default_factory=lambda: _not_provided_obs("INR")
    )
    post_harvest_loss_pct: ProvenanceObservation[float] = Field(
        default_factory=lambda: _not_provided_obs("%")
    )
    actual_harvest_date: Optional[date] = None
    market_name: Optional[str] = Field(default=None, max_length=120)
    data_quality: DataQuality = DataQuality.FARMER_PROVIDED
    source_id: str = Field(default="FARMER_PROVIDED", min_length=1, max_length=64)
    calibration_policy_note: str = (
        "Capture-only telemetry; MCDA weights and forecast models are NOT adjusted automatically."
    )

    @classmethod
    def from_raw_actuals(cls, raw: Dict[str, Any]) -> Tuple["CropOutcomeActuals", List[str]]:
        """Extracts canonical typed outcome fields from flexible/legacy actuals dicts."""
        notes: List[str] = []
        raw = raw or {}

        def _make_avail(val: float, unit: str, orig_val: Any = None, orig_unit: Optional[str] = None) -> ProvenanceObservation[float]:
            return ProvenanceObservation(
                value=float(val),
                unit=unit,
                source="Farmer Outcome Report",
                source_id="FARMER_PROVIDED",
                data_quality=DataQuality.FARMER_PROVIDED,
                missing_status=MissingDataStatus.AVAILABLE,
                original_value=orig_val if orig_val is not None else float(val),
                original_unit=orig_unit or unit,
            )

        # 1. Yield -> canonical t/ha
        yield_obs = _not_provided_obs("t/ha")
        raw_yt = raw.get("actual_yield_t_ha") if raw.get("actual_yield_t_ha") is not None else raw.get("yield_t_ha")
        if raw_yt is not None:
            try:
                v = float(raw_yt)
                if math.isfinite(v) and v >= 0.0:
                    yield_obs = _make_avail(round(v, 4), "t/ha")
                else:
                    notes.append("actual_yield_t_ha must be non-negative and finite.")
            except (TypeError, ValueError):
                notes.append("Could not parse yield_t_ha numerically.")
        elif raw.get("yield_kg") is not None and (raw.get("area_ha") is not None or raw.get("area_acres") is not None):
            try:
                tonnes = mass_to_tonnes(float(raw["yield_kg"]), "kg")
                ha = (
                    area_to_hectares(float(raw["area_ha"]), "ha")
                    if raw.get("area_ha") is not None
                    else area_to_hectares(float(raw["area_acres"]), "acres")
                )
                yield_obs = _make_avail(round(tonnes / ha, 4), "t/ha", orig_val=raw["yield_kg"], orig_unit="kg")
            except (TypeError, ValueError, UnitConversionError) as exc:
                notes.append(f"Yield conversion skipped: {exc}")

        # 2. Realised price -> canonical INR/tonne
        price_obs = _not_provided_obs("INR/t")
        if raw.get("actual_realised_price_inr_per_tonne") is not None:
            try:
                p_val = float(raw["actual_realised_price_inr_per_tonne"])
                if math.isfinite(p_val) and p_val >= 0.0:
                    price_obs = _make_avail(round(p_val, 2), "INR/t")
                else:
                    notes.append("actual_realised_price_inr_per_tonne must be non-negative and finite.")
            except (TypeError, ValueError):
                notes.append("Could not parse actual_realised_price_inr_per_tonne numerically.")
        else:
            raw_p = None
            for k in ("realised_price", "actual_price", "selling_price", "modal_price", "price_per_unit"):
                if raw.get(k) is not None:
                    raw_p = raw[k]
                    break
            if raw_p is not None:
                p_unit = str(raw.get("price_unit") or raw.get("realised_price_unit") or "INR/tonne")
                try:
                    conv_p = price_to_inr_per_tonne(float(raw_p), p_unit)
                    price_obs = _make_avail(conv_p, "INR/t", orig_val=raw_p, orig_unit=p_unit)
                except (TypeError, ValueError, UnitConversionError) as exc:
                    price_obs = ProvenanceObservation(
                        value=None,
                        unit="INR/t",
                        source="Farmer Outcome Report",
                        source_id="FARMER_PROVIDED",
                        data_quality=DataQuality.UNAVAILABLE,
                        missing_status=MissingDataStatus.UNIT_INCOMPATIBLE,
                        notes=str(exc),
                    )
                    notes.append(f"Price conversion marked UNIT_INCOMPATIBLE: {exc}")

        # 3. Actual total cost -> canonical INR
        cost_obs = _not_provided_obs("INR")
        raw_cost = raw.get("actual_cost_inr") if raw.get("actual_cost_inr") is not None else raw.get("total_cost_inr")
        if raw_cost is not None:
            try:
                c_val = float(raw_cost)
                if math.isfinite(c_val) and c_val >= 0.0:
                    cost_obs = _make_avail(round(c_val, 2), "INR")
                else:
                    notes.append("actual_cost_inr must be non-negative and finite.")
            except (TypeError, ValueError):
                notes.append("Could not parse actual_cost_inr numerically.")

        # 4. Post-harvest loss (%)
        loss_obs = _not_provided_obs("%")
        raw_loss = raw.get("post_harvest_loss_pct")
        if raw_loss is not None:
            try:
                l_val = float(raw_loss)
                if math.isfinite(l_val) and 0.0 <= l_val <= 100.0:
                    loss_obs = _make_avail(round(l_val, 2), "%")
                else:
                    notes.append("post_harvest_loss_pct must be between 0 and 100.")
            except (TypeError, ValueError):
                notes.append("Could not parse post_harvest_loss_pct numerically.")

        # 5. Harvest date & market name
        h_date: Optional[date] = None
        raw_date = raw.get("actual_harvest_date") or raw.get("harvest_date")
        if isinstance(raw_date, date) and not isinstance(raw_date, datetime):
            h_date = raw_date
        elif isinstance(raw_date, str) and raw_date.strip():
            try:
                h_date = date.fromisoformat(raw_date.strip()[:10])
            except ValueError:
                notes.append(f"Invalid actual_harvest_date '{raw_date}'.")

        mkt = raw.get("market_name") or raw.get("mandi_name")
        mkt_clean = str(mkt).strip()[:120] if isinstance(mkt, str) and mkt.strip() else None

        return (
            cls(
                actual_yield_t_ha=yield_obs,
                actual_realised_price_inr_per_tonne=price_obs,
                actual_cost_inr=cost_obs,
                post_harvest_loss_pct=loss_obs,
                actual_harvest_date=h_date,
                market_name=mkt_clean,
                data_quality=DataQuality.FARMER_PROVIDED,
                source_id="FARMER_PROVIDED",
            ),
            notes,
        )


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
    actuals: Dict[str, Any] = Field(default_factory=dict)
    typed_actuals: Optional[CropOutcomeActuals] = None

    @field_validator("actuals")
    @classmethod
    def _validate_actuals_size(cls, v):
        if v is None:
            return {}
        if not isinstance(v, dict):
            raise ValueError("actuals must be an object.")
        if len(v) > 64:
            raise ValueError("actuals may contain at most 64 fields.")
        serialized = json.dumps(v, default=str)
        if len(serialized) > 20000:
            raise ValueError("actuals payload exceeds 20KB.")
        return v
