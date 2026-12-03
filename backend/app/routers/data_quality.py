"""Data quality monitoring and ingestion status API routes."""

from datetime import datetime, timezone
from typing import Any, Dict
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.constants import DataQuality, ValidationStatus
from app.models.climate import WeatherObservation
from app.models.economics import CultivationCostRecord, MarketPriceTrend
from app.models.ingestion import IngestionRun

router = APIRouter(prefix="/data-quality", tags=["Data Quality"])


def _dataset_summary(db: Session, model: Any, date_attr: str, quality_attr: str = "data_quality") -> Dict[str, Any]:
    total = db.query(model).count()
    valid = db.query(model).filter(model.validation_status == ValidationStatus.VALID.value).count()
    flagged = db.query(model).filter(model.validation_status == ValidationStatus.FLAGGED.value).count()
    rejected = db.query(model).filter(model.validation_status == ValidationStatus.REJECTED.value).count()
    latest_date_row = db.query(getattr(model, date_attr)).order_by(getattr(model, date_attr).desc()).first()
    latest_fetch_row = db.query(model.fetched_at).order_by(model.fetched_at.desc()).first()

    if total == 0:
        status = DataQuality.UNAVAILABLE.value
    elif db.query(model).filter(getattr(model, quality_attr) == DataQuality.LIVE.value).first():
        status = DataQuality.LIVE.value
    elif db.query(model).filter(getattr(model, quality_attr) == DataQuality.HISTORICAL.value).first():
        status = DataQuality.HISTORICAL.value
    else:
        status = DataQuality.STALE.value

    return {
        "data_quality": status,
        "total_records": total,
        "valid_records": valid,
        "flagged_records": flagged,
        "rejected_records": rejected,
        "latest_observation_date": (
            latest_date_row[0].isoformat() if latest_date_row and latest_date_row[0] else None
        ),
        "last_fetched_at": (
            latest_fetch_row[0].isoformat() if latest_fetch_row and latest_fetch_row[0] else None
        ),
    }


@router.get("/status")
def get_data_quality_status(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Returns truthful freshness, validation, and background job status for all core datasets."""
    recent_runs = (
        db.query(IngestionRun)
        .order_by(IngestionRun.started_at.desc())
        .limit(10)
        .all()
    )
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "datasets": {
            "market_prices": _dataset_summary(db, MarketPriceTrend, "observation_date"),
            "weather_observations": _dataset_summary(db, WeatherObservation, "observation_date"),
            "cultivation_costs": _dataset_summary(db, CultivationCostRecord, "effective_date"),
        },
        "recent_ingestion_runs": [
            {
                "id": r.id,
                "job_name": r.job_name,
                "status": r.status,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
                "records_fetched": r.records_fetched,
                "records_inserted": r.records_inserted,
                "records_skipped_duplicate": r.records_skipped_duplicate,
                "records_flagged": r.records_flagged,
                "records_rejected": r.records_rejected,
                "error_message": r.error_message,
            }
            for r in recent_runs
        ],
    }

