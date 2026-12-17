"""Model registry, walk-forward evaluation metrics, and prediction history API routes."""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy import case, func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.forecasting.price_forecaster import price_forecaster_service
from app.intelligence.forecasting.yield_forecaster import yield_forecaster
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory
from app.models.user import User, UserRole
from app.services.forecast_evaluation import ACTUAL_EVALUATION_VERSION
from app.routers.auth import get_current_user

router = APIRouter(prefix="/models", tags=["Forecasting Models"])


class BacktestRequest(BaseModel):
    commodity: str = Field(..., min_length=1)
    district: str = Field(..., min_length=1)
    market: Optional[str] = None
    price_unit: Optional[str] = None
    frequency: str = Field(default="monthly")
    horizon: int = Field(default=6, ge=1, le=24)
    candidate_models: Optional[List[str]] = None


def _require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin privileges required to trigger model training/backtesting.",
        )
    return current_user


@router.get("/status")
def get_models_status(
    commodity: Optional[str] = Query(default=None),
    district: Optional[str] = Query(default=None),
    deployment_status: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Lists registered forecasting model versions and accurate aggregate deployment counts."""
    query = db.query(ForecastModelVersion)
    if commodity and commodity.strip():
        query = query.filter(ForecastModelVersion.commodity_name.ilike(f"%{commodity.strip()}%"))
    if district and district.strip():
        query = query.filter(ForecastModelVersion.district.ilike(f"%{district.strip()}%"))
    if deployment_status and deployment_status.strip():
        query = query.filter(
            ForecastModelVersion.deployment_status == deployment_status.strip().upper()
        )

    deployment = ForecastModelVersion.deployment_status
    counts = dict(query.with_entities(deployment, func.count()).group_by(deployment).all())
    total_count = sum(counts.values())
    status_rank = case(
        (deployment == "PROMOTED", 0),
        (deployment == "VALIDATED", 1),
        else_=2,
    )
    rows = (
        query.order_by(
            status_rank,
            ForecastModelVersion.created_at.desc(),
            ForecastModelVersion.id.desc(),
        )
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {
        "count": total_count,
        "total_count": total_count,
        "returned_count": len(rows),
        "promoted_count": counts.get("PROMOTED", 0),
        "validated_count": counts.get("VALIDATED", 0),
        "rejected_count": counts.get("REJECTED", 0),
        "limit": limit,
        "offset": offset,
        "models": [
            {
                "id": r.id,
                "model_name": r.model_name,
                "model_version": r.model_version,
                "commodity": r.commodity_name,
                "district": r.district,
                "market": r.market_name,
                "price_unit": r.price_unit,
                "frequency": r.frequency,
                "horizon": r.horizon,
                "passed_validation_gate": r.passed_validation_gate,
                "deployment_status": r.deployment_status,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ],
    }


@router.get("/metrics")
def get_model_metrics(
    commodity: Optional[str] = Query(default=None),
    district: Optional[str] = Query(default=None),
    frequency: Optional[str] = Query(default=None),
    horizon: Optional[int] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Returns chronological walk-forward evaluation metrics across registered models."""
    query = db.query(ForecastModelVersion)
    if commodity and commodity.strip():
        query = query.filter(ForecastModelVersion.commodity_name.ilike(f"%{commodity.strip()}%"))
    if district and district.strip():
        query = query.filter(ForecastModelVersion.district.ilike(f"%{district.strip()}%"))
    if frequency and frequency.strip():
        query = query.filter(ForecastModelVersion.frequency == frequency.strip().lower())
    if horizon is not None:
        query = query.filter(ForecastModelVersion.horizon == horizon)

    rows = query.order_by(ForecastModelVersion.created_at.desc()).limit(50).all()
    return {
        "count": len(rows),
        "evaluations": [
            {
                "id": r.id,
                "model_name": r.model_name,
                "model_version": r.model_version,
                "commodity": r.commodity_name,
                "district": r.district,
                "market": r.market_name,
                "frequency": r.frequency,
                "horizon": r.horizon,
                "validation_method": r.validation_method,
                "backtest_folds": r.backtest_folds,
                "observation_count": r.observation_count,
                "mae": r.mae,
                "rmse": r.rmse,
                "mape": r.mape,
                "smape": r.smape,
                "bias": r.bias,
                "directional_accuracy": r.directional_accuracy,
                "interval_coverage": r.interval_coverage,
                "baseline_mae": r.baseline_mae,
                "baseline_rmse": r.baseline_rmse,
                "passed_validation_gate": r.passed_validation_gate,
                "gate_notes": r.gate_notes,
                "deployment_status": r.deployment_status,
                "training_start_date": r.training_start_date.isoformat() if r.training_start_date else None,
                "training_end_date": r.training_end_date.isoformat() if r.training_end_date else None,
                "training_dataset_hash": r.training_dataset_hash,
            }
            for r in rows
        ],
    }


@router.get("/predictions")
def get_prediction_history(
    commodity: Optional[str] = Query(default=None),
    district: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Returns stored forecast prediction history and prediction intervals."""
    query = db.query(PriceForecastHistory)
    if commodity and commodity.strip():
        query = query.filter(PriceForecastHistory.commodity_name.ilike(f"%{commodity.strip()}%"))
    if district and district.strip():
        query = query.filter(PriceForecastHistory.district.ilike(f"%{district.strip()}%"))

    rows = query.order_by(PriceForecastHistory.created_at.desc()).limit(50).all()
    return {
        "count": len(rows),
        "predictions": [
            {
                "id": r.id,
                "model_version_id": r.model_version_id,
                "commodity": r.commodity_name,
                "district": r.district,
                "market": r.market_name,
                "price_unit": r.price_unit,
                "frequency": r.frequency,
                "horizon": r.horizon,
                "origin_date": r.origin_date.isoformat(),
                "target_date": r.target_date.isoformat(),
                "expected_price": float(r.expected_price) if r.expected_price is not None else None,
                "lower_prediction_bound": float(r.lower_prediction_bound) if r.lower_prediction_bound is not None else None,
                "upper_prediction_bound": float(r.upper_prediction_bound) if r.upper_prediction_bound is not None else None,
                "actual_price": (
                    float(r.actual_price)
                    if r.actual_price is not None
                    and r.actual_evaluation_version == ACTUAL_EVALUATION_VERSION
                    else None
                ),
                "actual_evaluation_version": r.actual_evaluation_version,
                "actual_price_status": (
                    "VERIFIED"
                    if r.actual_price is not None
                    and r.actual_evaluation_version == ACTUAL_EVALUATION_VERSION
                    else "LEGACY_UNVERIFIED"
                    if r.actual_price is not None
                    else "PENDING"
                ),
                "data_quality": r.data_quality,
                "status": r.status,
            }
            for r in rows
        ],
    }


@router.post("/backtest")
def run_model_backtest(
    req: BacktestRequest,
    _admin: User = Depends(_require_admin),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Evaluates candidate forecasting models via chronological walk-forward validation (no auto-promotion)."""
    return price_forecaster_service.evaluate_and_register_models(
        db=db,
        commodity=req.commodity,
        district=req.district,
        market=req.market,
        price_unit=req.price_unit,
        frequency=req.frequency,
        horizon=req.horizon,
        candidate_models=req.candidate_models,
    )


@router.get("/forecast")
def get_market_price_forecast(
    commodity: str = Query(..., min_length=1),
    district: str = Query(..., min_length=1),
    market: Optional[str] = Query(default=None),
    frequency: str = Query(default="daily"),
    horizon: int = Query(default=7, ge=1, le=30),
    allow_validated_candidate: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Generates a calibrated market price forecast (e.g. 7/14/30 days) or returns unavailable."""
    return price_forecaster_service.forecast_harvest_price(
        db=db,
        commodity=commodity,
        district=district,
        market=market,
        frequency=frequency,
        horizon=horizon,
        allow_validated_candidate=allow_validated_candidate,
        persist_history=False,
    )


@router.get("/yield-evaluate")
def evaluate_yield_models_endpoint(
    crop: str = Query(..., min_length=1),
    district: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Evaluates supervised yield regression candidates against rolling-mean baseline."""
    return yield_forecaster.evaluate_yield_models(db=db, crop_name=crop, district=district)

