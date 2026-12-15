"""Weather, historical weather observations, and agricultural alert API routes."""

from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.processing.evidence import today_ist
from app.models.climate import WeatherObservation
from app.services.data_fetcher import data_fetcher_service
from app.services.official_weather_alerts import fetch_official_weather_alerts

router = APIRouter(prefix="/weather", tags=["Weather"])


@router.get("")
def get_weather(
    lat: float = Query(..., ge=-90, le=90, description="GPS latitude"),
    lng: float = Query(..., ge=-180, le=180, description="GPS longitude"),
):
    """Return current weather, a seven-day short-range forecast, and agricultural alerts."""
    weather = data_fetcher_service.fetch_climate_baseline(lat, lng)
    if weather.get("status") == "unavailable" or weather.get("current") is None:
        return {
            "latitude": lat,
            "longitude": lng,
            "status": "unavailable",
            "data_quality": DataQuality.UNAVAILABLE.value,
            "message": "Weather data currently unavailable for this location.",
            "current": None,
            "forecast": [],
            "alerts": [],
        }
    return {
        "latitude": lat,
        "longitude": lng,
        "status": "available",
        "data_quality": DataQuality.LIVE.value if weather.get("is_live") else DataQuality.UNAVAILABLE.value,
        **weather,
    }


@router.get("/alerts")
async def get_official_alerts(
    state: str = Query(default="Kerala", max_length=80, description="State name"),
    district: str = Query(default="", max_length=80, description="District name"),
):
    """Return active official NDMA SACHET / IMD-SDMA CAP 1.2 weather alerts for the district."""
    return await fetch_official_weather_alerts(state=state, district=district)


@router.get("/history")
def get_weather_history(
    district: str = Query(..., min_length=1, description="District name"),
    limit: int = Query(default=90, ge=1, le=3650),
    db: Session = Depends(get_db),
):
    """Return stored daily historical weather observations for the requested district."""
    rows = (
        db.query(WeatherObservation)
        .filter(
            WeatherObservation.district.ilike(district.strip()),
            WeatherObservation.validation_status != ValidationStatus.REJECTED.value,
            WeatherObservation.observation_type == "HISTORICAL_DAILY",
            WeatherObservation.data_quality == DataQuality.HISTORICAL.value,
            WeatherObservation.observation_date <= today_ist(),
        )
        .order_by(WeatherObservation.observation_date.desc())
        .limit(limit)
        .all()
    )
    if not rows:
        return {
            "status": "unavailable",
            "data_quality": DataQuality.UNAVAILABLE.value,
            "district": district.strip(),
            "observations": [],
        }

    rows_chrono = list(reversed(rows))
    return {
        "status": "available",
        "data_quality": DataQuality.HISTORICAL.value,
        "district": rows_chrono[0].district,
        "state": rows_chrono[0].state,
        "spatial_precision": rows_chrono[0].spatial_precision,
        "count": len(rows_chrono),
        "observations": [
            {
                "date": r.observation_date.isoformat(),
                "rainfall_mm": r.rainfall_mm,
                "temp_max_c": r.temp_max_c,
                "temp_min_c": r.temp_min_c,
                "temp_mean_c": r.temp_mean_c,
                "relative_humidity_pct": r.relative_humidity_pct,
                "wind_speed_max_kmh": r.wind_speed_max_kmh,
                "solar_radiation_mj_m2": r.solar_radiation_mj_m2,
                "et0_evapotranspiration_mm": r.et0_evapotranspiration_mm,
                "soil_moisture_0_to_7cm": r.soil_moisture_0_to_7cm,
                "source": r.source_name,
                "data_quality": r.data_quality,
                "validation_status": r.validation_status,
            }
            for r in rows_chrono
        ],
    }
