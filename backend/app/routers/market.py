"""Live Mandi market prices and agricultural commodity historical price trends."""

from typing import Any, Dict, List, Literal, Optional
from datetime import timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.processing.normalizer import compute_market_data_quality, normalize_district_name, normalize_state_name, parse_observation_date
from app.models.economics import FuelPriceIndex, MarketPriceTrend
from app.services.agmarknet_fetcher import agmarknet_fetcher
from app.services.daily_mandi import cached_records, district_records
from app.services.market_bulletin import coverage, has_recent_report, report_records
from app.services.crop_advice_availability import crop_advice_availability
from app.intelligence.processing.evidence import market_evidence, today_ist
from app.intelligence.processing.validator import validate_market_record
from sqlalchemy import func
from app.services.retail_fuel import regional_rates
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from app.routers.onboarding import get_authorized_farmer_profile
from app.services.market_routes import road_options
from app.services.kerala_farm_prices import monthly_prices
from fastapi.concurrency import run_in_threadpool

router = APIRouter(prefix="/market", tags=["Market Prices"])


class TripRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    plot_id: int = Field(gt=0)
    destination_lat: Optional[float] = Field(default=None, ge=-90, le=90)
    destination_lon: Optional[float] = Field(default=None, ge=-180, le=180)


@router.post("/trips")
async def market_trips(request: TripRequest, profile=Depends(get_authorized_farmer_profile)):
    plot = next((p for p in profile.plots if p.id == request.plot_id and p.farmer_confirmed), None)
    if not plot:
        raise HTTPException(404, "Confirmed plot not found")
    if (request.destination_lat is None) != (request.destination_lon is None):
        raise HTTPException(422, "Both destination coordinates are required")
    pin = None
    if request.destination_lat is not None:
        pin = (round(request.destination_lat, 4), round(request.destination_lon, 4))
    return await road_options(plot.latitude, plot.longitude, pin)


def _latest_db_fuel_rates(
    db: Session, district: str, state: str
) -> Optional[Dict[str, Any]]:
    """Return latest valid FuelPriceIndex row when live scraping is unavailable."""
    clean_dist = normalize_district_name(district.strip()) if district.strip() else ""
    clean_state = state.strip()
    if clean_state.lower() in ("india", "unknown"):
        clean_state = ""

    attempts = []
    if clean_dist:
        q = db.query(FuelPriceIndex).filter(FuelPriceIndex.district.ilike(clean_dist))
        if clean_state:
            q = q.filter(FuelPriceIndex.state.ilike(clean_state))
        attempts.append((q, "DISTRICT"))
    if clean_state:
        q = db.query(FuelPriceIndex).filter(FuelPriceIndex.state.ilike(clean_state))
        attempts.append((q, "STATE"))

    for query, level in attempts:
        rows = (
            query.order_by(
                FuelPriceIndex.effective_date.is_(None),
                FuelPriceIndex.effective_date.desc(),
                FuelPriceIndex.updated_at.desc(),
            )
            .limit(10)
            .all()
        )
        for row in rows:
            petrol = row.petrol_rate_per_liter
            diesel = row.diesel_rate_per_liter
            if petrol is None or diesel is None or petrol <= 0 or diesel <= 0:
                continue
            source = row.official_source or "fuel_price_index_db"
            is_official = source.lower().startswith(
                ("ppac", "omc", "indian oil", "bpcl", "hpcl")
            )
            return {
                "petrol_rate_per_liter": float(petrol),
                "diesel_rate_per_liter": float(diesel),
                "source": source,
                "official": is_official,
                "effective_date": row.effective_date.isoformat() if row.effective_date else None,
                "data_quality": row.data_quality or DataQuality.HISTORICAL.value,
                "is_live": False,
                "status": "AVAILABLE",
                "geographic_resolution": level,
            }
    return None


@router.get("/fuel")
async def fuel_prices(
    district: str = Query("", max_length=80),
    state: str = Query("", max_length=80),
    db: Session = Depends(get_db),
):
    live = await regional_rates(district, state)
    if isinstance(live, dict) and live.get("status") == "AVAILABLE":
        return live
    fallback = _latest_db_fuel_rates(db, district, state)
    return fallback or live


def _format_price_entry(record: Dict[str, Any]) -> Dict[str, Any]:
    commodity = record.get("commodity_name") or record.get("crop") or "Unknown"
    modal = float(record.get("modal_price") or record.get("price") or 0.0)
    min_p = float(record["min_price"]) if record.get("min_price") is not None else None
    max_p = float(record["max_price"]) if record.get("max_price") is not None else None
    unit = record.get("price_unit") or record.get("unit") or "quintal"
    mandi = record.get("mandi_name") or record.get("mandi") or ""
    district = record.get("district") or ""
    state = record.get("state") or ""

    trend = record.get("change_percent")
    if trend is not None:
        try:
            trend = float(trend)
        except (ValueError, TypeError):
            trend = None

    raw_obs = record.get("observation_date") or record.get("trend_date") or record.get("arrival_date")
    if raw_obs is not None and hasattr(raw_obs, "isoformat"):
        obs_date_str = raw_obs.isoformat()
        parsed_obs = parse_observation_date(raw_obs)
    else:
        obs_date_str = str(raw_obs) if raw_obs else None
        parsed_obs = parse_observation_date(raw_obs)

    raw_fetched = record.get("fetched_at")
    fetched_at_str = raw_fetched.isoformat() if hasattr(raw_fetched, "isoformat") else (str(raw_fetched) if raw_fetched else None)

    is_live = bool(record.get("is_live", False))
    explicit_dq = record.get("data_quality")
    if explicit_dq:
        dq = str(explicit_dq)
    else:
        stale_hours = int(getattr(settings, "MARKET_STALE_HOURS", 48))
        dt_fetched = raw_fetched if hasattr(raw_fetched, "tzinfo") else None
        dq = compute_market_data_quality(
            is_live=is_live,
            observation_date=parsed_obs,
            fetched_at=dt_fetched,
            stale_hours=stale_hours,
        ).value

    is_fresh = bool(record.get("is_fresh", dq == DataQuality.LIVE.value))
    if dq == DataQuality.LIVE.value and (
        not parsed_obs or parsed_obs != today_ist() or not is_fresh or not is_live
    ):
        dq = DataQuality.STALE.value
        is_fresh = False

    advice = crop_advice_availability(
        commodity, state=state, district=district, price_available=True
    )
    return {
        "crop": commodity,
        "commodity_name": commodity,
        "variety": record.get("variety"),
        "grade": record.get("grade"),
        "price": modal,
        "modal_price": modal,
        "min_price": min_p,
        "max_price": max_p,
        "unit": unit,
        "price_unit": unit,
        "arrival_quantity": record.get("arrival_quantity"),
        "change_percent": trend,
        "mandi": mandi,
        "mandi_name": mandi,
        "district": district,
        "state": state,
        "sector": record.get("sector", "CROP"),
        "official_source": record.get("official_source", "Agmarknet APMC Portal / State Marketing Board"),
        "observation_date": obs_date_str,
        "fetched_at": fetched_at_str,
        "is_live": is_live and dq == DataQuality.LIVE.value,
        "is_fresh": is_fresh and is_live and dq == DataQuality.LIVE.value,
        "data_quality": dq,
        "validation_status": record.get("validation_status", ValidationStatus.VALID.value),
        "data_type": "reference_market_price",
        "price_available": True,
        "advice_available": advice.advice_available,
        "advice_unavailable_reason": advice.advice_unavailable_reason,
        "agronomic_advice_available": advice.advice_available,
        "advisory_status": "SUPPORTED" if advice.advice_available else "PRICE_ONLY_NO_AGRONOMIC_ADVICE",
        "advisory_note": advice.advice_unavailable_reason,
    }


def _db_row_to_dict(r: MarketPriceTrend) -> Dict[str, Any]:
    is_fresh = bool(r.is_live) and agmarknet_fetcher.is_data_fresh(
        r.fetched_at,
        max_age_hours=int(getattr(settings, "MARKET_STALE_HOURS", 48)),
    )
    return {
        "commodity_name": r.commodity_name,
        "variety": r.variety,
        "grade": r.grade,
        "modal_price": r.modal_price,
        "min_price": r.min_price,
        "max_price": r.max_price,
        "price_unit": r.price_unit,
        "arrival_quantity": r.arrival_quantity,
        "mandi_name": r.mandi_name,
        "district": r.district,
        "state": r.state,
        "sector": r.sector,
        "official_source": r.official_source,
        "observation_date": r.observation_date or r.arrival_date or (r.fetched_at.date() if r.fetched_at else None),
        "fetched_at": r.fetched_at,
        "is_live": bool(r.is_live) and is_fresh,
        "is_fresh": is_fresh,
        "data_quality": r.data_quality,
        "validation_status": r.validation_status,
    }


def _latest_market_entries(
    db: Session, *, district: Optional[str] = None, state: Optional[str] = None,
    crop: Optional[str] = None, limit: Optional[int] = None, recent_only: bool = False,
) -> List[Dict[str, Any]]:
    """Rank valid observations in SQL so the API only loads the latest rows."""
    m = MarketPriceTrend
    ordering = (m.observation_date.desc(), m.fetched_at.desc(), m.id.desc())
    rank = func.row_number().over(
        partition_by=(
            func.lower(m.state), func.lower(m.district), func.lower(m.mandi_name),
            func.lower(m.commodity_name), func.lower(func.trim(func.coalesce(m.variety, ""))),
            func.lower(func.trim(func.coalesce(m.grade, ""))), func.lower(m.price_unit),
        ),
        order_by=ordering,
    )
    query = db.query(m.id.label("price_id"), rank.label("position")).filter(*market_evidence())
    if recent_only:
        query = query.filter(m.observation_date >= today_ist() - timedelta(days=7))
    if district and district.strip():
        query = query.filter(func.lower(m.district) == district.strip().lower())
    if state and state.strip():
        query = query.filter(func.lower(m.state) == state.strip().lower())
    if crop and crop.strip():
        query = query.filter(m.commodity_name.ilike(f"%{crop.strip()}%"))

    ranked = query.subquery()
    rows = (
        db.query(m)
        .join(ranked, m.id == ranked.c.price_id)
        .filter(ranked.c.position == 1)
        .order_by(*ordering)
    )
    if limit is not None:
        rows = rows.limit(limit)
    return [_format_price_entry(_db_row_to_dict(row)) for row in rows]


@router.get("/farm-references")
async def farm_references(crop: Literal["paddy", "groundnut"]):
    """Historical Kerala farm wholesale observations, separate from daily prices."""
    return await monthly_prices(crop)


@router.get("/reporting")
def market_reporting(db: Session = Depends(get_db)):
    """Published district observations from the last national sync, dates in IST."""
    return coverage(db)


@router.get("/prices")
def get_mandi_prices(
    district: Optional[str] = Query(default=None, description="Filter by district name"),
    crop: Optional[str] = Query(default=None, description="Filter by crop/commodity name"),
    state: Optional[str] = Query(default=None, description="Filter by state name"),
    db: Session = Depends(get_db),
    limit: Optional[int] = Query(default=None, ge=1, le=1000, description="Maximum number of rows to return"),
    background_tasks: BackgroundTasks = None,
    recent_only: bool = False,
) -> List[Dict[str, Any]]:
    """
    Returns latest APMC mandi prices per commodity/mandi filtered by district, state, or crop.
    Excludes REJECTED and demo_seed records, and preserves honest LIVE/HISTORICAL/STALE labels.
    """
    limit_value = limit if isinstance(limit, int) else None
    if district:
        district = normalize_district_name(district)
        if not district:
            return []
    if state:
        state = normalize_state_name(state)
    entries = _latest_market_entries(
        db, district=district, state=state, crop=crop, limit=limit_value, recent_only=recent_only,
    )
    today = today_ist()
    if district and district.strip():
        published = report_records(db, district, state, crop, today)
        # Priority-district history and the national bulletin are independent.
        # Never allow a single existing market to hide another town or grade.
        live_items = published
        if not has_recent_report(published, today):
            # Return today's publication immediately. Refresh other grades after
            # the response without passing the request's DB session to a task.
            if background_tasks is not None and any(
                row.get("observation_date") == today.isoformat() for row in published
            ):
                live_items = published + cached_records(district, state, today)
                background_tasks.add_task(district_records, district, state, today)
            else:
                live_items = published + district_records(district, state, today)
    elif entries:
        return entries
    else:
        live_items = agmarknet_fetcher.fetch_live_mandi_prices(
            district=district, state=state, commodity=crop, allow_archive_fallback=False,
        )
    if not live_items:
        return entries
    results = []
    for item in live_items:
        if item.get("validation_status", "VALID") != "VALID" or item.get("is_live") is not True:
            continue
        check = validate_market_record(item, today=today)
        row = check.normalized
        if not row or check.status != ValidationStatus.VALID or row["observation_date"] > today:
            continue
        if recent_only and row["observation_date"] < today - timedelta(days=7):
            continue
        if district and district.strip().lower() != row["district"].lower():
            continue
        if state and state.strip().lower() != row["state"].lower():
            continue
        if crop and crop.strip().lower() not in row["commodity_name"].lower():
            continue
        results.append(_format_price_entry(row))

    # Keep distinct grades, varieties and mandis even if only some reported today.
    newest = {}
    for result in sorted(
        entries + results,
        key=lambda r: (r["observation_date"] or "", r["is_live"], r["fetched_at"] or ""),
        reverse=True,
    ):
        key = tuple((result.get(k) or "").strip().casefold() for k in (
            "state", "district", "mandi_name", "commodity_name", "variety", "grade", "price_unit",
        ))
        newest.setdefault(key, result)
    return list(newest.values())[:limit_value]


@router.get("/search")
def search_crops(
    query: str = Query(..., min_length=1, description="Crop search query"),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Searches latest non-rejected commodities across all active mandis."""
    return _latest_market_entries(db, crop=query) if query.strip() else []


@router.get("/history")
def get_price_history(
    crop: str = Query(..., description="Crop name to fetch historical trends"),
    district: Optional[str] = Query(default=None, description="District filter"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Returns dated chronological historical observations recorded in the database.
    If no observations exist for this crop and region, returns status: unavailable.
    Never invents synthetic multipliers or fake historical price curves.
    """
    c_clean = crop.strip().lower()
    query = db.query(MarketPriceTrend).filter(
        MarketPriceTrend.commodity_name.ilike(f"%{c_clean}%"),
        *market_evidence(),
    )
    if district and district.strip():
        query = query.filter(func.lower(MarketPriceTrend.district) == district.strip().lower())

    records = query.order_by(
        MarketPriceTrend.observation_date.asc(),
        MarketPriceTrend.fetched_at.asc(),
    ).all()
    advice = crop_advice_availability(crop, db=db, district=district, price_available=bool(records))
    if not records:
        return {
            "status": "unavailable",
            "data_quality": DataQuality.UNAVAILABLE.value,
            "crop": crop,
            "price_available": False,
            "advice_available": advice.advice_available,
            "advice_unavailable_reason": advice.advice_unavailable_reason,
            "agronomic_advice_available": advice.advice_available,
            "advisory_status": "SUPPORTED" if advice.advice_available else "PRICE_ONLY_NO_AGRONOMIC_ADVICE",
            "message": f"Historical price observations for '{crop}' are unavailable for this region.",
            "history": [],
        }

    history = [
        {
            "date": (
                r.observation_date.isoformat()
                if r.observation_date is not None
                else (r.fetched_at.isoformat() if hasattr(r.fetched_at, "isoformat") else str(r.fetched_at))
            ),
            "observation_date": r.observation_date.isoformat() if r.observation_date else None,
            "fetched_at": r.fetched_at.isoformat() if hasattr(r.fetched_at, "isoformat") else str(r.fetched_at),
            "price": float(r.modal_price),
            "modal_price": float(r.modal_price),
            "min_price": float(r.min_price),
            "max_price": float(r.max_price),
            "unit": r.price_unit,
            "mandi": r.mandi_name,
            "variety": r.variety,
            "grade": r.grade,
            "arrival_quantity": r.arrival_quantity,
            "source": r.official_source,
            "data_quality": r.data_quality,
            "validation_status": r.validation_status,
        }
        for r in records
    ]
    return {
        "status": "available",
        "crop": crop,
        "price_available": True,
        "advice_available": advice.advice_available,
        "advice_unavailable_reason": advice.advice_unavailable_reason,
        "agronomic_advice_available": advice.advice_available,
        "advisory_status": "SUPPORTED" if advice.advice_available else "PRICE_ONLY_NO_AGRONOMIC_ADVICE",
        "advisory_note": advice.advice_unavailable_reason,
        "count": len(history),
        "history": history,
    }


@router.get("/forecast")
def get_market_forecast(
    crop: str = Query(..., min_length=1, description="Commodity/crop name"),
    district: str = Query(default="Palakkad", description="Target district"),
    market: Optional[str] = Query(default=None, description="Specific mandi/market filter"),
    frequency: str = Query(default="monthly", pattern="^(daily|weekly|monthly)$"),
    horizon: int = Query(default=6, ge=1, le=24, description="Forecast horizon in periods"),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """
    Returns harvest-horizon market price forecast ONLY from an explicitly PROMOTED
    validated model; returns status: 'unavailable' with null values otherwise.
    """
    from app.intelligence.forecasting.price_forecaster import price_forecaster_service

    forecast = price_forecaster_service.forecast_harvest_price(
        db=db,
        commodity=crop,
        district=district,
        market=market,
        frequency=frequency,
        horizon=horizon,
        allow_validated_candidate=False,
        persist_history=True,
    )
    advice = crop_advice_availability(
        crop,
        db=db,
        state=forecast.get("state"),
        district=district,
        price_available=forecast.get("status") == "available",
    )
    forecast.update(
        {
            "crop": crop,
            "price_available": forecast.get("status") == "available",
            "advice_available": advice.advice_available,
            "advice_unavailable_reason": advice.advice_unavailable_reason,
            "advisory_status": "SUPPORTED" if advice.advice_available else "PRICE_ONLY_NO_AGRONOMIC_ADVICE",
        }
    )
    return forecast
