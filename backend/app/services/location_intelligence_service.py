"""Location-aware agricultural knowledge-base resolver and 6-tier geographic fallback hierarchy."""

from datetime import datetime, timedelta, timezone
import logging
import math
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.intelligence.constants import DISTRICT_CENTROIDS, DataQuality, ValidationStatus
from app.intelligence.ingestion.fuel_ingestor import fuel_ingestor
from app.intelligence.ingestion.soil_ingestor import is_valid_coordinates, soil_ingestor
from app.intelligence.processing.normalizer import normalize_district_name, normalize_state_name
from app.models.climate import HistoricalClimateData, WeatherObservation
from sqlalchemy import func
from app.core.config import settings
from app.intelligence.processing.evidence import market_evidence, today_ist
from app.models.economics import (
    CultivationCostRecord,
    DistrictCropProduction,
    MarketPriceTrend,
)
from app.models.user import FarmerProfile
from app.services.geographic_master_service import geographic_master_service

logger = logging.getLogger(__name__)

GEOGRAPHIC_TIERS = (
    "FARM_LEVEL",
    "NEARBY_OBSERVATIONS",
    "BLOCK_TALUK",
    "DISTRICT",
    "STATE",
    "REGIONAL_BASELINE",
)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlon / 2) ** 2
    )
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def _nearest_known_district(latitude: float, longitude: float) -> Tuple[Optional[str], Optional[str], Optional[float]]:
    best_dist: Optional[str] = None
    best_state: Optional[str] = None
    best_km: Optional[float] = None
    for dist_name, (st_name, d_lat, d_lon) in DISTRICT_CENTROIDS.items():
        km = _haversine_km(latitude, longitude, d_lat, d_lon)
        if best_km is None or km < best_km:
            best_km = km
            best_dist = dist_name
            best_state = st_name
    return best_dist, best_state, best_km


def _to_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def resolve_weather_for_location(
    db: Session,
    *,
    state: str,
    district: str,
    latitude: Optional[float],
    longitude: Optional[float],
    cache_ttl_hours: int = 6,
) -> Dict[str, Any]:
    """Resolve weather from cached DB observations/forecasts without fabricating missing values."""
    now = datetime.now(timezone.utc)
    day = today_ist()
    w = WeatherObservation
    query = db.query(w).filter(
        func.lower(w.state) == (state or "").strip().lower(),
        func.lower(w.district) == (district or "").strip().lower(),
        w.validation_status == ValidationStatus.VALID.value,
    )
    if is_valid_coordinates(latitude, longitude):
        query = query.filter(w.latitude.between(latitude - 0.05, latitude + 0.05),
                             w.longitude.between(longitude - 0.05, longitude + 0.05))
    daily = {}
    for row in query.filter(
        w.observation_type == "HISTORICAL_DAILY",
        w.observation_date.between(day - timedelta(days=30), day - timedelta(days=1)),
    ).order_by(w.observation_date.desc(), w.fetched_at.desc(), w.id.desc()):
        daily.setdefault(row.observation_date, row)
    obs_rows = list(daily.values())
    tier = "DISTRICT"
    forecast_rows = (
        query.with_entities(w.observation_date).distinct()
        .filter(
            WeatherObservation.observation_type == "FORECAST_DAILY",
            w.observation_date.between(day, day + timedelta(days=6)),
            w.fetched_at.between(now - timedelta(hours=36), now),
        )
        .order_by(WeatherObservation.observation_date.asc())
        .limit(7)
        .all()
    )

    if obs_rows:
        temps = [r.temp_mean_c for r in obs_rows if r.temp_mean_c is not None]
        rains = [r.rainfall_mm for r in obs_rows if r.rainfall_mm is not None]
        humids = [r.relative_humidity_pct for r in obs_rows if r.relative_humidity_pct is not None]
        latest_obs = obs_rows[0]
        fetched_at = _to_utc(latest_obs.fetched_at)
        is_stale = fetched_at is None or (now - fetched_at) > timedelta(hours=cache_ttl_hours) or (today_ist() - latest_obs.observation_date).days > 7
        return {
            "status": "AVAILABLE",
            "geographic_resolution": tier,
            "data_quality": DataQuality.STALE.value if is_stale else (latest_obs.data_quality or DataQuality.HISTORICAL.value),
            "is_stale": is_stale,
            "source": latest_obs.source_name or "weather_observations",
            "last_updated_at": fetched_at.isoformat() if fetched_at else None,
            "temperature_c": round(sum(temps) / len(temps), 2) if temps else None,
            "rainfall_mm": round(sum(rains), 2) if rains else None,
            "humidity_pct": round(sum(humids) / len(humids), 2) if humids else None,
            "observation_count": len(obs_rows),
            "forecast_days_available": len(forecast_rows),
        }

    # Legacy monthly summaries have no state column. Only use an unambiguous
    # district in the state recorded in the reference registry.
    climate_row = (
        db.query(HistoricalClimateData)
        .filter(HistoricalClimateData.district.ilike(district),
                bool(district in DISTRICT_CENTROIDS and
                     DISTRICT_CENTROIDS[district][0].casefold() == (state or "").casefold()),
                HistoricalClimateData.month == today_ist().month,
                HistoricalClimateData.period_end < today_ist(),
                HistoricalClimateData.source_name.isnot(None),
                HistoricalClimateData.observation_count > 0)
        .order_by(HistoricalClimateData.period_end.desc(), HistoricalClimateData.id.desc())
        .first()
    )
    if climate_row is not None:
        avg_t = round((climate_row.avg_temp_min_c + climate_row.avg_temp_max_c) / 2.0, 2)
        return {
            "status": "AVAILABLE",
            "geographic_resolution": "DISTRICT",
            "data_quality": DataQuality.HISTORICAL.value,
            "is_stale": True,
            "source": climate_row.source_name,
            "period_start": climate_row.period_start,
            "period_end": climate_row.period_end,
            "last_updated_at": None,
            "temperature_c": avg_t,
            "rainfall_mm": climate_row.avg_monthly_rainfall_mm,
            "humidity_pct": None,
            "observation_count": climate_row.observation_count,
            "forecast_days_available": len(forecast_rows),
        }

    return {
        "status": "UNAVAILABLE",
        "geographic_resolution": "REGIONAL_BASELINE",
        "data_quality": DataQuality.UNAVAILABLE.value,
        "is_stale": True,
        "source": "none",
        "last_updated_at": None,
        "temperature_c": None,
        "rainfall_mm": None,
        "humidity_pct": None,
        "observation_count": 0,
        "forecast_days_available": len(forecast_rows),
    }


def resolve_market_for_location(
    db: Session,
    *,
    state: str,
    district: str,
    cache_ttl_hours: int = 24,
) -> Dict[str, Any]:
    """Resolve nearby mandi prices, historical trends, and arrivals from persisted knowledge base."""
    now = datetime.now(timezone.utc)
    tier = "DISTRICT"
    scope = db.query(MarketPriceTrend).filter(
        func.lower(MarketPriceTrend.district) == district.strip().lower(),
        func.lower(MarketPriceTrend.state) == state.strip().lower(),
        *market_evidence(),
    )
    rows = scope.order_by(MarketPriceTrend.observation_date.desc()).limit(100).all() if district and state else []
    if not rows:
        return {
            "observation_days": 0,
            "status": "UNAVAILABLE",
            "geographic_resolution": tier,
            "data_quality": DataQuality.UNAVAILABLE.value,
            "is_stale": True,
            "last_updated_at": None,
            "mandis": [],
            "commodities_covered": 0,
        }

    latest_fetch = max((_to_utc(r.fetched_at) for r in rows if r.fetched_at is not None), default=None)
    is_stale = (rows[0].observation_date < today_ist() or latest_fetch is None
                or (now - latest_fetch) > timedelta(hours=cache_ttl_hours))
    mandis = sorted({r.mandi_name for r in rows if r.mandi_name})
    commodities = sorted({r.commodity_name for r in rows if r.commodity_name})
    return {
        "status": "AVAILABLE",
        "geographic_resolution": tier,
        "data_quality": DataQuality.STALE.value if is_stale else (rows[0].data_quality or DataQuality.HISTORICAL.value),
        "is_stale": is_stale,
        "source": rows[0].source_id or "market_price_trends",
        "last_updated_at": latest_fetch.isoformat() if latest_fetch else None,
        "current_agmarknet": sorted({
            r.commodity_name.casefold() for r in rows
            if r.is_live and r.observation_date == today_ist() and not is_stale
            and r.source_id in {"data_gov_in_agmarknet", f"data_gov_in:{settings.DATA_GOV_IN_RESOURCE_ID}"}
            and r.commodity_name and r.fetched_at and now - _to_utc(r.fetched_at) <= timedelta(hours=cache_ttl_hours)
            and r.data_quality == DataQuality.LIVE.value
        }),
        "observation_days": scope.with_entities(func.count(func.distinct(MarketPriceTrend.observation_date))).scalar(),
        "last_observation": rows[0].observation_date.isoformat(),
        "mandis": mandis[:10],
        "commodities_covered": len(commodities),
        "record_count": len(rows),
    }


def resolve_location_agricultural_context(
    db: Session,
    *,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    state: Optional[str] = None,
    district: Optional[str] = None,
    sub_district: Optional[str] = None,
    village: Optional[str] = None,
    geo_type: Optional[str] = None,
    location_source: str = "GPS",
    farmer_profile: Optional[FarmerProfile] = None,
    plot_id: Optional[int] = None,
    allow_remote_soil: bool = False,
) -> Dict[str, Any]:
    """Resolve full location-aware agricultural context using the 6-tier geographic hierarchy."""
    resolved_state = normalize_state_name(state) if state else ""
    resolved_district = normalize_district_name(district) if district else ""
    nearest_km: Optional[float] = None

    if (not is_valid_coordinates(latitude, longitude)) and farmer_profile is not None:
        for plot in list(getattr(farmer_profile, "plots", None) or []):
            if plot_id is not None and plot.id != plot_id:
                continue
            plat = getattr(plot, "latitude", None)
            plon = getattr(plot, "longitude", None)
            if is_valid_coordinates(plat, plon):
                latitude = plat
                longitude = plon
                location_source = getattr(plot, "measurement_source", None) or "MAPPED_PLOT_CENTROID"
                break

    geo_resolution = geographic_master_service.resolve_location(
        db,
        locality_name=village or sub_district,
        geo_type=geo_type,
        district=resolved_district or None,
        state=resolved_state or None,
        latitude=latitude if is_valid_coordinates(latitude, longitude) else None,
        longitude=longitude if is_valid_coordinates(latitude, longitude) else None,
    )
    resolved_block: Optional[str] = None
    resolved_panchayat: Optional[str] = None
    if geo_resolution.status == "RESOLVED" and geo_resolution.location is not None:
        if not resolved_district and geo_resolution.location.district:
            resolved_district = geo_resolution.location.district
        if not resolved_state and geo_resolution.location.state:
            resolved_state = geo_resolution.location.state
        for node in geo_resolution.parent_chain:
            if node.geo_type in ("BLOCK", "TALUK") and resolved_block is None:
                resolved_block = node.official_name
            if node.geo_type in ("GRAMA_PANCHAYAT", "MUNICIPALITY") and resolved_panchayat is None:
                resolved_panchayat = node.official_name

    if not resolved_district and is_valid_coordinates(latitude, longitude):
        n_dist, n_state, n_km = _nearest_known_district(float(latitude), float(longitude))
        if n_dist:
            resolved_district = n_dist
            if not resolved_state and n_state:
                resolved_state = n_state
            nearest_km = round(n_km, 2) if n_km is not None else None

    if not resolved_state and resolved_district in DISTRICT_CENTROIDS:
        resolved_state = DISTRICT_CENTROIDS[resolved_district][0]

    soil_res = soil_ingestor.resolve_soil_with_provenance(
        db,
        farmer_profile_id=farmer_profile.id if farmer_profile is not None else None,
        plot_id=plot_id,
        latitude=latitude if is_valid_coordinates(latitude, longitude) else None,
        longitude=longitude if is_valid_coordinates(latitude, longitude) else None,
        state=resolved_state or "Kerala",
        district=resolved_district or None,
        taluk=sub_district,
        block=resolved_block,
        panchayat=resolved_panchayat,
        village=village,
        geo_id=geo_resolution.location.geo_id if geo_resolution.location else None,
        coordinate_source=location_source,
        allow_remote_soilgrids=allow_remote_soil,
    )
    src_cls = soil_res.get("source_classification")
    geo_cov = soil_res.get("geographic_coverage") or {}
    if src_cls == "FARMER_LABORATORY":
        soil_tier = "FARM_LEVEL"
    elif src_cls == "DISTRICT_SURVEY_ESTIMATE":
        soil_tier = soil_res.get("spatial_resolution") or "VILLAGE_PANCHAYAT"
    elif src_cls == "SOILGRIDS_SPATIAL_ESTIMATE":
        soil_tier = (
            "DISTRICT_CENTROID"
            if geo_cov.get("is_district_centroid")
            else ("PLOT_COORDINATE_250M" if soil_res.get("is_plot_specific") else "NEARBY_OBSERVATIONS")
        )
    else:
        soil_tier = "UNAVAILABLE"

    weather_res = resolve_weather_for_location(
        db,
        state=resolved_state,
        district=resolved_district,
        latitude=latitude,
        longitude=longitude,
    )
    market_res = resolve_market_for_location(
        db,
        state=resolved_state,
        district=resolved_district,
    )

    fuel_row = fuel_ingestor.get_latest_diesel_rate(
        db, state=resolved_state, district=resolved_district
    ) if resolved_state and resolved_district else None
    if fuel_row and (fuel_row.district.casefold() != resolved_district.casefold()
                     or fuel_row.state.casefold() != resolved_state.casefold()
                     or fuel_row.effective_date != today_ist()):
        fuel_row = None
    prod_count = (
        db.query(DistrictCropProduction)
        .filter(DistrictCropProduction.district.ilike(resolved_district),
                DistrictCropProduction.state.ilike(resolved_state),
                DistrictCropProduction.validation_status == ValidationStatus.VALID.value,
                DistrictCropProduction.publication_date <= today_ist())
        .count()
        if resolved_district
        else 0
    )
    cost_count = (
        db.query(CultivationCostRecord)
        .filter(CultivationCostRecord.district.ilike(resolved_district),
                CultivationCostRecord.state.ilike(resolved_state),
                CultivationCostRecord.active_on(today_ist()))
        .count()
        if resolved_district
        else 0
    )

    warnings: List[str] = []
    if weather_res["status"] == "UNAVAILABLE":
        warnings.append(f"Historical weather observations are unavailable for {resolved_district or 'this location'}.")
    elif weather_res["is_stale"]:
        warnings.append("Cached weather observations may be stale; refresh recommended.")
    if market_res["status"] == "UNAVAILABLE":
        warnings.append(f"Persisted mandi price records are unavailable for {resolved_district or 'this location'}.")
    elif market_res["is_stale"]:
        warnings.append("Cached mandi market prices may be stale; refresh recommended.")
    if soil_res.get("status") in ("UNAVAILABLE", "INSUFFICIENT_DATA"):
        warnings.append("Soil measurements and spatial estimates are unavailable for this location.")

    return {
        "location": {
            "latitude": latitude,
            "longitude": longitude,
            "village": village,
            "sub_district": sub_district or resolved_block,
            "block": resolved_block,
            "panchayat": resolved_panchayat,
            "geo_id": geo_resolution.location.geo_id if geo_resolution.location else None,
            "geo_type": geo_resolution.location.geo_type if geo_resolution.location else None,
            "geo_resolution_status": geo_resolution.status,
            "geo_match_method": geo_resolution.match_method,
            "district": resolved_district or None,
            "state": resolved_state or None,
            "country": "India",
            "location_source": location_source,
            "nearest_reference_district_km": nearest_km,
        },
        "geo_resolution": geo_resolution.to_dict(),
        "soil": {**soil_res, "geographic_resolution": soil_tier},
        "weather": weather_res,
        "market": market_res,
        "fuel": {
            "status": "AVAILABLE" if fuel_row is not None else "UNAVAILABLE",
            "source": fuel_row.official_source if fuel_row else None,
            "official": bool(fuel_row and fuel_row.official_source.lower().startswith(("ppac","omc","indian oil","bpcl","hpcl"))),
            "diesel_rate_per_liter": fuel_row.diesel_rate_per_liter if fuel_row else None,
            "petrol_rate_per_liter": fuel_row.petrol_rate_per_liter if fuel_row else None,
            "effective_date": fuel_row.effective_date.isoformat() if fuel_row and fuel_row.effective_date else None,
            "geographic_resolution": "DISTRICT" if fuel_row and fuel_row.district else ("STATE" if fuel_row else "REGIONAL_BASELINE"),
        },
        "production_records_available": prod_count,
        "cultivation_cost_records_available": cost_count,
        "stale_warnings": warnings,
    }
