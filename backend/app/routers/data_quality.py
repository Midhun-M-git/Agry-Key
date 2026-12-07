"""Data quality monitoring, source configuration status, and ingestion coverage routes."""

from datetime import datetime, timezone
from typing import Any, Dict
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.dataset_adapters import FUTURE_DATASET_ADAPTERS, redact_secrets
from app.models.climate import WeatherObservation
from app.models.economics import (
    CultivationCostRecord,
    DistrictCropProduction,
    FuelPriceIndex,
    MarketPriceTrend,
)
from app.models.ingestion import IngestionCheckpoint, IngestionRun
from app.models.soil import FarmerSoilHealthCard, SoilSpatialEstimate
from app.services.agmarknet_fetcher import agmarknet_fetcher

router = APIRouter(prefix="/data-quality", tags=["Data Quality"])


def _dataset_summary(db: Session, model: Any, date_attr: str, quality_attr: str = "data_quality") -> Dict[str, Any]:
    total = db.query(model).count()
    valid = db.query(model).filter(model.validation_status == ValidationStatus.VALID.value).count()
    flagged = db.query(model).filter(model.validation_status == ValidationStatus.FLAGGED.value).count()
    rejected = db.query(model).filter(model.validation_status == ValidationStatus.REJECTED.value).count()
    col = getattr(model, date_attr)
    earliest_date_row = db.query(func.min(col)).first()
    latest_date_row = db.query(func.max(col)).first()
    latest_fetch_row = db.query(func.max(model.fetched_at)).first()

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
        "earliest_observation_date": (
            earliest_date_row[0].isoformat() if earliest_date_row and earliest_date_row[0] else None
        ),
        "latest_observation_date": (
            latest_date_row[0].isoformat() if latest_date_row and latest_date_row[0] else None
        ),
        "last_fetched_at": (
            latest_fetch_row[0].isoformat() if latest_fetch_row and latest_fetch_row[0] else None
        ),
    }


def build_data_quality_status(db: Session) -> Dict[str, Any]:
    recent_runs = (
        db.query(IngestionRun)
        .order_by(IngestionRun.started_at.desc())
        .limit(10)
        .all()
    )
    checkpoints = (
        db.query(IngestionCheckpoint)
        .order_by(IngestionCheckpoint.updated_at.desc())
        .limit(10)
        .all()
    )
    last_success = (
        db.query(IngestionRun)
        .filter(IngestionRun.status == "SUCCESS")
        .order_by(IngestionRun.completed_at.desc())
        .first()
    )

    valid_market = db.query(MarketPriceTrend).filter(
        (MarketPriceTrend.source_id.is_(None)) | (MarketPriceTrend.source_id != "demo_seed"),
        MarketPriceTrend.validation_status != ValidationStatus.REJECTED.value,
    )
    distinct_commodities = valid_market.with_entities(MarketPriceTrend.commodity_name).distinct().count()
    distinct_districts = valid_market.with_entities(MarketPriceTrend.district).distinct().count()
    distinct_mandis = valid_market.with_entities(MarketPriceTrend.mandi_name).distinct().count()

    api_key = agmarknet_fetcher._effective_api_key()
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source_configuration": {
            "data_gov_in_configured": agmarknet_fetcher.is_configured(),
            "data_gov_in_resource_id": agmarknet_fetcher._effective_resource_id() or None,
            "last_successful_ingestion_at": (
                last_success.completed_at.isoformat()
                if last_success and last_success.completed_at
                else None
            ),
            "adapters": {
                k: {
                    "implemented": spec.implemented,
                    "resource_id_env": spec.resource_id_env,
                    "description": spec.description,
                }
                for k, spec in FUTURE_DATASET_ADAPTERS.items()
            },
        },
        "market_coverage": {
            "distinct_commodities": distinct_commodities,
            "distinct_districts": distinct_districts,
            "distinct_mandis": distinct_mandis,
        },
        "datasets": {
            "market_prices": _dataset_summary(db, MarketPriceTrend, "observation_date"),
            "weather_observations": _dataset_summary(db, WeatherObservation, "observation_date"),
            "cultivation_costs": _dataset_summary(db, CultivationCostRecord, "effective_date"),
            "crop_productions": _dataset_summary(db, DistrictCropProduction, "publication_date"),
            "soil_spatial_estimates": _dataset_summary(db, SoilSpatialEstimate, "fetched_at"),
            "fuel_prices": {
                "data_quality": DataQuality.HISTORICAL.value if db.query(FuelPriceIndex).count() > 0 else DataQuality.UNAVAILABLE.value,
                "total_records": db.query(FuelPriceIndex).count(),
            },
            "farmer_soil_health_cards": {
                "data_quality": DataQuality.FARMER_PROVIDED.value if db.query(FarmerSoilHealthCard).count() > 0 else DataQuality.UNAVAILABLE.value,
                "total_records": db.query(FarmerSoilHealthCard).count(),
            },
        },
        "checkpoints": [
            {
                "source_key": cp.source_key,
                "resource_id": cp.resource_id,
                "last_status": cp.last_status,
                "next_offset": cp.next_offset,
                "page_size": cp.page_size,
                "pages_processed": cp.pages_processed,
                "total_remote_records": cp.total_remote_records,
                "earliest_observation_date": cp.earliest_observation_date.isoformat() if cp.earliest_observation_date else None,
                "latest_observation_date": cp.latest_observation_date.isoformat() if cp.latest_observation_date else None,
                "last_error": redact_secrets(cp.last_error, [api_key]) if cp.last_error else None,
                "updated_at": cp.updated_at.isoformat() if cp.updated_at else None,
            }
            for cp in checkpoints
        ],
        "recent_ingestion_runs": [
            {
                "id": r.id,
                "job_name": r.job_name,
                "resource_id": r.resource_id,
                "status": r.status,
                "started_at": r.started_at.isoformat() if r.started_at else None,
                "completed_at": r.completed_at.isoformat() if r.completed_at else None,
                "pages_processed": r.pages_processed,
                "records_fetched": r.records_fetched,
                "records_inserted": r.records_inserted,
                "records_skipped_duplicate": r.records_skipped_duplicate,
                "records_flagged": r.records_flagged,
                "records_rejected": r.records_rejected,
                "earliest_observation_date": r.earliest_observation_date.isoformat() if r.earliest_observation_date else None,
                "latest_observation_date": r.latest_observation_date.isoformat() if r.latest_observation_date else None,
                "error_message": redact_secrets(r.error_message, [api_key]) if r.error_message else None,
            }
            for r in recent_runs
        ],
    }


@router.get("/status")
def get_data_quality_status(db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Returns truthful freshness, coverage, checkpoint state, and validation status (no secrets exposed)."""
    return build_data_quality_status(db)
