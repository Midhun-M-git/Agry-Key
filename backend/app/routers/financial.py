"""Phase 5 FastAPI Router for Integrated Financial Decision Engine & Forecast Reconciliation."""

from datetime import date
from typing import Any, Dict, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.schemas.financial import CropComparisonRequest, CropComparisonResponse
from app.services.agricultural_data_service import agricultural_data_service
from app.services.financial_decision_service import (
    financial_decision_service,
    reconcile_and_evaluate_forecasts,
)

router = APIRouter(prefix="/financial", tags=["Financial Decision Engine"])


@router.post("/compare-crops", response_model=CropComparisonResponse)
def compare_crops_financial(
    req: CropComparisonRequest,
    db: Session = Depends(get_db),
):
    """
    Compares crops across suitability, yield, cultivation costs, market prices/forecasts,
    expected profit, break-even price, scenario risk, and evidence confidence.
    """
    if req.crops is not None:
        if not req.crops:
            raise HTTPException(status_code=422, detail="crops list cannot be empty when specified.")
        unsupported = [c for c in req.crops if agricultural_data_service.get_crop_profile(c) is None]
        if unsupported:
            raise HTTPException(
                status_code=422,
                detail=f"Unsupported crop(s): {', '.join(unsupported)}. Check /api/v1/crops/catalog for supported crops.",
            )

    area_unit_norm = req.area_unit.strip().lower()
    is_hectares = area_unit_norm in ("hectares", "hectare", "ha")
    area_acres = None if is_hectares else req.farm_area
    area_ha = req.farm_area if is_hectares else None

    soil = req.soil_info
    wat = req.water_availability
    costs_dict = (
        {k: [item.model_dump() for item in items] for k, items in req.farmer_costs_by_crop.items()}
        if req.farmer_costs_by_crop
        else None
    )
    prices_dict = (
        {k: v.model_dump() for k, v in req.farmer_prices_by_crop.items()}
        if req.farmer_prices_by_crop
        else None
    )

    try:
        return financial_decision_service.compare_crops(
            crops=req.crops,
            state=req.state,
            district=req.district,
            taluk=req.taluk,
            area_acres=area_acres,
            area_ha=area_ha,
            season=req.season,
            soil_type=soil.soil_type if soil else None,
            soil_ph=soil.soil_ph if soil else None,
            nitrogen_kg_ha=soil.nitrogen_kg_ha if soil else None,
            phosphorus_kg_ha=soil.phosphorus_kg_ha if soil else None,
            potassium_kg_ha=soil.potassium_kg_ha if soil else None,
            organic_carbon_pct=soil.organic_carbon_pct if soil else None,
            drainage=soil.drainage if soil else None,
            use_regional_soil_estimate=soil.use_regional_soil_estimate if soil else False,
            irrigation_available=wat.irrigation_available if wat else None,
            water_source=wat.water_source if wat else None,
            rainfall_mm=wat.rainfall_mm if wat else None,
            temperature_c=wat.temperature_c if wat else None,
            humidity_pct=wat.humidity_pct if wat else None,
            farmer_costs_by_crop=costs_dict,
            farmer_prices_by_crop=prices_dict,
            allow_scale_of_finance_estimates=req.allow_scale_of_finance_estimates,
            preferred_market=req.preferred_market,
            mandi_distance_km=req.mandi_distance_km,
            marketable_yield_pct=req.marketable_yield_pct,
            additional_selling_cost_inr=req.additional_selling_cost_inr,
            additional_selling_costs_by_crop=req.additional_selling_costs_by_crop,
            allow_validated_forecast=req.allow_validated_forecast,
            db=db,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/forecast-evaluation")
def get_forecast_evaluation(
    commodity: Optional[str] = Query(default=None),
    district: Optional[str] = Query(default=None),
    as_of_date: Optional[date] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Evaluates persisted forecast predictions against realized market observations strictly without future leakage."""
    return reconcile_and_evaluate_forecasts(
        db=db,
        commodity=commodity,
        district=district,
        as_of_date=as_of_date,
        persist_actuals=False,
    )

