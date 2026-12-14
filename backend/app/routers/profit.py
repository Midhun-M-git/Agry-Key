"""Profit Intelligence API — farmer-scoped profit predictions, outcomes, and
privacy-aware regional supply aggregates.

All prediction/outcome endpoints require an authenticated FARMER/ADMIN account
with an owned FarmerProfile; ownership is resolved server-side and explicit
plot selection is validated against that profile. Regional supply exposes only
aggregates above a minimum distinct-farmer threshold.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.user import User
from app.routers.auth import get_optional_user
from app.routers.crops import (
    _resolve_authenticated_geography,
    _resolve_authorized_farmer_profile_id,
    _resolve_authorized_plot,
)
from app.schemas.profit_intelligence import (
    FarmerCropOutcomeRequest,
    ProfitPredictRequest,
)
from app.services.profit_intelligence_service import profit_intelligence_service

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/profit", tags=["Profit Intelligence"])


def _require_farmer_profile(
    db: Session, current_user: Optional[User]
) -> int:
    """Resolve the caller's own farmer profile or reject the request."""
    profile_id = _resolve_authorized_farmer_profile_id(None, current_user, db)
    if profile_id is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=(
                "Authentication with a farmer profile is required for "
                "profit intelligence."
            ),
            headers={"WWW-Authenticate": "Bearer"},
        )
    return profile_id


@router.post("/predict")
def predict_profit(
    req: ProfitPredictRequest,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Run the full profit pipeline for the authenticated farmer and persist
    an immutable prediction snapshot."""
    profile_id = _require_farmer_profile(db, current_user)
    plot = _resolve_authorized_plot(req.plot_id, profile_id, db)

    (
        eff_state,
        eff_district,
        eff_taluk,
        eff_village,
        eff_lat,
        eff_lon,
        eff_block,
        eff_panchayat,
        eff_geo_id,
        eff_coord_source,
    ) = _resolve_authenticated_geography(
        authorized_profile_id=profile_id,
        db=db,
        state=req.state,
        district=req.district,
        taluk=req.taluk,
        village=req.village,
        block=req.block,
        panchayat=req.panchayat,
        geo_id=req.geo_id,
        latitude=req.latitude,
        longitude=req.longitude,
        plot_id=req.plot_id,
    )

    try:
        return profit_intelligence_service.predict(
            db,
            farmer_profile_id=profile_id,
            plot=plot,
            state=eff_state,
            district=eff_district,
            taluk=eff_taluk,
            village=eff_village,
            block=eff_block,
            panchayat=eff_panchayat,
            geo_id=eff_geo_id,
            latitude=eff_lat,
            longitude=eff_lon,
            coordinate_source=eff_coord_source,
            farm_area=req.farm_area,
            area_unit=req.area_unit,
            season=req.season,
            crops=req.crops,
            excluded_crops=req.excluded_crops,
            planting_date=req.planting_date,
            budget_inr=req.budget_inr,
            risk_tolerance=req.risk_tolerance,
            preferred_market=req.preferred_market,
            mandi_distance_km=req.mandi_distance_km,
            farmer_costs_by_crop=req.farmer_costs_by_crop,
            farmer_prices_by_crop=req.farmer_prices_by_crop,
            marketable_yield_pct=req.marketable_yield_pct,
            additional_selling_cost_inr=req.additional_selling_cost_inr,
            selling_costs_by_crop=req.selling_costs_by_crop,
            allow_scale_of_finance_estimates=req.allow_scale_of_finance_estimates,
            allow_validated_forecast=req.allow_validated_forecast,
            use_regional_soil_estimate=req.use_regional_soil_estimate,
            share_regional_intention=req.share_regional_intention,
            intended_crop=req.intended_crop,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        )
    except Exception:  # noqa: BLE001 - never leak internals to API clients
        logger.exception("Profit prediction failed for farmer %s", profile_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Profit prediction failed due to an internal error. Please try again.",
        )


@router.get("/predictions")
def list_predictions(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """List the authenticated farmer's stored profit predictions."""
    profile_id = _require_farmer_profile(db, current_user)
    return profit_intelligence_service.list_history(
        db, farmer_profile_id=profile_id, limit=limit, offset=offset
    )


@router.get("/predictions/{prediction_id}")
def get_prediction(
    prediction_id: int,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Fetch one stored prediction with full ranked results."""
    profile_id = _require_farmer_profile(db, current_user)
    prediction = profit_intelligence_service.get_prediction(
        db, prediction_id=prediction_id, farmer_profile_id=profile_id
    )
    if prediction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prediction not found.",
        )
    return profit_intelligence_service.get_prediction_detail(db, prediction=prediction)


@router.get("/predictions/{prediction_id}/outcomes")
def get_prediction_outcomes(
    prediction_id: int,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Predicted-vs-actual comparison for a stored prediction."""
    profile_id = _require_farmer_profile(db, current_user)
    prediction = profit_intelligence_service.get_prediction(
        db, prediction_id=prediction_id, farmer_profile_id=profile_id
    )
    if prediction is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Prediction not found.",
        )
    return profit_intelligence_service.get_actual_outcome(db, prediction=prediction)


@router.post("/outcomes", status_code=status.HTTP_201_CREATED)
def record_outcome(
    req: FarmerCropOutcomeRequest,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Record a farmer-reported actual outcome for a crop."""
    profile_id = _require_farmer_profile(db, current_user)
    plot = _resolve_authorized_plot(req.plot_id, profile_id, db)
    try:
        outcome = profit_intelligence_service.record_outcome(
            db,
            farmer_profile_id=profile_id,
            prediction_id=req.prediction_id,
            crop_name=req.crop_name,
            plot_id=plot.id if plot is not None else req.plot_id,
            actuals=req.actuals,
            typed_actuals=req.typed_actuals,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    comparison = profit_intelligence_service.compare_outcome_to_prediction(
        db, outcome=outcome
    )
    return {
        "id": outcome.id,
        "prediction_id": outcome.prediction_id,
        "crop_name": outcome.crop_name,
        "validation_status": outcome.validation_status,
        "validation_notes": outcome.validation_notes,
        "created_at": outcome.created_at.isoformat() if outcome.created_at else None,
        "typed_actuals": comparison.get("typed_actuals"),
        "comparison": comparison,
    }


@router.post("/outcomes/compare")
def record_and_compare_outcome(
    req: FarmerCropOutcomeRequest,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Record an outcome and return predicted-vs-actual error comparison (or explicit unavailable status)."""
    profile_id = _require_farmer_profile(db, current_user)
    plot = _resolve_authorized_plot(req.plot_id, profile_id, db)
    try:
        outcome = profit_intelligence_service.record_outcome(
            db,
            farmer_profile_id=profile_id,
            prediction_id=req.prediction_id,
            crop_name=req.crop_name,
            plot_id=plot.id if plot is not None else req.plot_id,
            actuals=req.actuals,
            typed_actuals=req.typed_actuals,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
        )
    comparison = profit_intelligence_service.compare_outcome_to_prediction(
        db, outcome=outcome
    )
    return {
        "id": outcome.id,
        "validation_status": outcome.validation_status,
        "validation_notes": outcome.validation_notes,
        **comparison,
    }


@router.get("/outcomes/{outcome_id}/comparison")
def get_outcome_comparison(
    outcome_id: int,
    current_user: Optional[User] = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    """Fetch predicted-vs-actual numeric errors for a stored outcome, or unavailable when unlinked."""
    profile_id = _require_farmer_profile(db, current_user)
    outcome = profit_intelligence_service.get_outcome(
        db, outcome_id=outcome_id, farmer_profile_id=profile_id
    )
    if outcome is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Outcome not found.",
        )
    return profit_intelligence_service.compare_outcome_to_prediction(
        db, outcome=outcome
    )


@router.get("/regional-supply")
def regional_supply(
    district: Optional[str] = Query(default=None, max_length=80),
    state: Optional[str] = Query(default=None, max_length=80),
    season: Optional[str] = Query(default=None, max_length=40),
    db: Session = Depends(get_db),
):
    """Aggregated declared crop intentions. Anonymous access allowed; only
    crops with >=5 distinct declaring farmers are disclosed."""
    return profit_intelligence_service.regional_supply(
        db, district=district, state=state, season=season
    )
