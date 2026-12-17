"""Data quality monitoring, source configuration status, and ingestion coverage routes."""

from datetime import datetime, timezone
from typing import Any, Dict
from fastapi import APIRouter, Depends
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.dataset_adapters import FUTURE_DATASET_ADAPTERS, redact_secrets
from app.models.climate import HistoricalClimateData, WeatherObservation
from app.models.economics import (
    CultivationCostRecord,
    DistrictCropProduction,
    FuelPriceIndex,
    MarketPriceTrend,
)
from app.models.farm import AgriculturalPlot
from app.models.forecasting import PriceForecastHistory
from app.models.ingestion import IngestionCheckpoint, IngestionRun
from app.models.soil import DistrictSoilSurvey, FarmerSoilHealthCard, SoilSpatialEstimate
from app.models.user import FarmerProfile
from app.services.agmarknet_fetcher import agmarknet_fetcher

router = APIRouter(prefix="/data-quality", tags=["Data Quality"])


PROVENANCE_CLASSIFICATIONS = {
    "market_prices": "OFFICIAL_SOURCE",
    "weather_observations": "HISTORICAL_OBSERVATION",
    "historical_climate_data": "HISTORICAL_OBSERVATION",
    "cultivation_costs": "OFFICIAL_SOURCE",
    "crop_productions": "OFFICIAL_SOURCE",
    "soil_spatial_estimates": "SOILGRIDS_SPATIAL_ESTIMATE",
    "district_soil_surveys": "DISTRICT_SURVEY_ESTIMATE",
    "fuel_prices": "OFFICIAL_SOURCE",
    "farmer_soil_health_cards": "FARMER_LABORATORY",
    "farmer_submitted_records": "FARMER_SUBMITTED",
    "price_forecast_history": "FORECAST_ESTIMATE",
}


def _missing_pct(db: Session, model: Any, field_names: list[str], total: int) -> Dict[str, float]:
    if total == 0:
        return {name: 100.0 for name in field_names}
    out: Dict[str, float] = {}
    for name in field_names:
        if hasattr(model, name):
            nulls = db.query(model).filter(getattr(model, name).is_(None)).count()
            out[name] = round((nulls / total) * 100.0, 2)
    return out


def _dataset_summary(
    db: Session,
    model: Any,
    date_attr: str,
    quality_attr: str = "data_quality",
    *,
    provenance_class: str = "OFFICIAL_SOURCE",
    required_fields: list[str] | None = None,
) -> Dict[str, Any]:
    total = db.query(model).count()
    valid = (
        db.query(model).filter(model.validation_status == ValidationStatus.VALID.value).count()
        if hasattr(model, "validation_status")
        else total
    )
    flagged = (
        db.query(model).filter(model.validation_status == ValidationStatus.FLAGGED.value).count()
        if hasattr(model, "validation_status")
        else 0
    )
    rejected = (
        db.query(model).filter(model.validation_status == ValidationStatus.REJECTED.value).count()
        if hasattr(model, "validation_status")
        else 0
    )
    col = getattr(model, date_attr) if hasattr(model, date_attr) else None
    earliest_date_row = db.query(func.min(col)).first() if col is not None else None
    latest_date_row = db.query(func.max(col)).first() if col is not None else None
    fetch_attr = "fetched_at" if hasattr(model, "fetched_at") else ("updated_at" if hasattr(model, "updated_at") else None)
    latest_fetch_row = db.query(func.max(getattr(model, fetch_attr))).first() if fetch_attr else None

    record_counts_by_quality: Dict[str, int] = {}
    if hasattr(model, quality_attr):
        quality_column = getattr(model, quality_attr)
        quality_rows = (
            db.query(quality_column, func.count())
            .group_by(quality_column)
            .all()
        )
        record_counts_by_quality = {
            str(quality or "UNCLASSIFIED"): int(count)
            for quality, count in quality_rows
        }

    if total == 0:
        status = DataQuality.UNAVAILABLE.value
    elif record_counts_by_quality.get(DataQuality.LIVE.value, 0):
        status = DataQuality.LIVE.value
    elif record_counts_by_quality.get(DataQuality.HISTORICAL.value, 0):
        status = DataQuality.HISTORICAL.value
    elif record_counts_by_quality.get(DataQuality.FARMER_PROVIDED.value, 0):
        status = DataQuality.FARMER_PROVIDED.value
    elif record_counts_by_quality.get(DataQuality.ESTIMATED.value, 0):
        status = DataQuality.ESTIMATED.value
    else:
        status = DataQuality.STALE.value

    return {
        "data_quality": status,
        "record_counts_by_quality": record_counts_by_quality,
        "live_records": record_counts_by_quality.get(DataQuality.LIVE.value, 0),
        "provenance_classification": provenance_class,
        "total_records": total,
        "valid_records": valid,
        "flagged_records": flagged,
        "rejected_records": rejected,
        "missing_field_pct": _missing_pct(db, model, required_fields or [], total),
        "earliest_observation_date": (
            earliest_date_row[0].isoformat() if earliest_date_row and hasattr(earliest_date_row[0], "isoformat") else None
        ),
        "latest_observation_date": (
            latest_date_row[0].isoformat() if latest_date_row and hasattr(latest_date_row[0], "isoformat") else None
        ),
        "last_fetched_at": (
            latest_fetch_row[0].isoformat() if latest_fetch_row and hasattr(latest_fetch_row[0], "isoformat") else None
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
    last_attempt = db.query(IngestionRun).order_by(IngestionRun.started_at.desc()).first()
    failed_ingestion_count = db.query(IngestionRun).filter(IngestionRun.status == "FAILED").count()
    total_duplicate_count = (
        db.query(func.coalesce(func.sum(IngestionRun.records_skipped_duplicate), 0)).scalar() or 0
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
            "last_attempted_ingestion_at": (
                last_attempt.started_at.isoformat()
                if last_attempt and last_attempt.started_at
                else None
            ),
            "failed_ingestion_count": int(failed_ingestion_count),
            "total_duplicate_skipped_count": int(total_duplicate_count),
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
            "market_prices": _dataset_summary(
                db,
                MarketPriceTrend,
                "observation_date",
                provenance_class=PROVENANCE_CLASSIFICATIONS["market_prices"],
                required_fields=["modal_price", "arrival_quantity"],
            ),
            "weather_observations": _dataset_summary(
                db,
                WeatherObservation,
                "observation_date",
                provenance_class=PROVENANCE_CLASSIFICATIONS["weather_observations"],
                required_fields=["rainfall_mm", "temp_mean_c", "relative_humidity_pct"],
            ),
            "historical_climate_data": _dataset_summary(
                db,
                HistoricalClimateData,
                "period_end",
                provenance_class=PROVENANCE_CLASSIFICATIONS["historical_climate_data"],
                required_fields=["avg_monthly_rainfall_mm", "avg_temp_min_c", "avg_temp_max_c",
                                 "source_name", "period_start", "period_end", "observation_count"],
            ),
            "cultivation_costs": _dataset_summary(
                db,
                CultivationCostRecord,
                "effective_date",
                provenance_class=PROVENANCE_CLASSIFICATIONS["cultivation_costs"],
                required_fields=["amount", "unit", "season"],
            ),
            "crop_productions": _dataset_summary(
                db,
                DistrictCropProduction,
                "publication_date",
                provenance_class=PROVENANCE_CLASSIFICATIONS["crop_productions"],
                required_fields=["cultivated_area_ha", "production_tonnes", "calculated_yield_t_ha"],
            ),
            "soil_spatial_estimates": _dataset_summary(
                db,
                SoilSpatialEstimate,
                "fetched_at",
                provenance_class=PROVENANCE_CLASSIFICATIONS["soil_spatial_estimates"],
                required_fields=["ph_level", "organic_carbon_percent", "total_nitrogen_cg_per_kg"],
            ),
            "district_soil_surveys": _dataset_summary(
                db,
                DistrictSoilSurvey,
                "tested_at",
                provenance_class=PROVENANCE_CLASSIFICATIONS["district_soil_surveys"],
                required_fields=["ph_level", "organic_carbon_percent"],
            ),
            "fuel_prices": _dataset_summary(
                db,
                FuelPriceIndex,
                "effective_date",
                provenance_class=PROVENANCE_CLASSIFICATIONS["fuel_prices"],
                required_fields=["diesel_rate_per_liter", "petrol_rate_per_liter"],
            ),
            "farmer_soil_health_cards": _dataset_summary(
                db,
                FarmerSoilHealthCard,
                "issue_date",
                provenance_class=PROVENANCE_CLASSIFICATIONS["farmer_soil_health_cards"],
                required_fields=["ph_level", "organic_carbon_percent"],
            ),
            "price_forecast_history": _dataset_summary(
                db,
                PriceForecastHistory,
                "target_date",
                provenance_class=PROVENANCE_CLASSIFICATIONS["price_forecast_history"],
                required_fields=["expected_price"],
            ),
            "farmer_submitted_records": {
                "data_quality": DataQuality.FARMER_PROVIDED.value
                if db.query(FarmerProfile).count() > 0
                else DataQuality.UNAVAILABLE.value,
                "provenance_classification": PROVENANCE_CLASSIFICATIONS["farmer_submitted_records"],
                "farmer_profiles_count": db.query(FarmerProfile).count(),
                "agricultural_plots_count": db.query(AgriculturalPlot).count(),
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
