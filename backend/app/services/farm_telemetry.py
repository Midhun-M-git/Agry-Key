"""Bounded concurrent provider lookups and pre-ranking evidence checks."""
import asyncio
from datetime import datetime, timezone
import math
from time import monotonic

import httpx

from app.core.config import settings
from app.schemas.soil import is_current_lab_date
from app.intelligence.decision.catalog_adapter import KAU_ICAR_SUPPLEMENTAL_METADATA

from app.intelligence.ingestion.soil_ingestor import soil_ingestor
from app.intelligence.processing.evidence import today_ist
from app.intelligence.processing.validator import validate_market_record
from app.services.agmarknet_fetcher import AgmarknetFetcher
from app.services.agricultural_data_service import agricultural_data_service
from app.services.retail_fuel import regional_rates

_cache = {}
_inflight = {}


async def cached(key, ttl, fetch):
    cached_entry = _cache.get(key)
    if cached_entry and cached_entry[0] > monotonic():
        return cached_entry[1]
    flight = (asyncio.get_running_loop(), key)
    if flight in _inflight:
        return await asyncio.shield(_inflight[flight])

    async def load():
        try:
            result = await asyncio.wait_for(fetch(), timeout=8)
        except (httpx.HTTPError, asyncio.TimeoutError, ValueError, TypeError, KeyError, IndexError, AttributeError):
            result = None
        finally:
            _inflight.pop(flight, None)
        if len(_cache) >= 512:
            _cache.pop(next(iter(_cache)))
        valid = result and (not isinstance(result, dict) or result.get("status") != "UNAVAILABLE")
        _cache[key] = (monotonic() + (ttl if valid else 30), result)
        return result

    _inflight[flight] = asyncio.create_task(load())
    return await asyncio.shield(_inflight[flight])


async def _json(url, params):
    async with httpx.AsyncClient(timeout=4) as client:
        for attempt in range(2):
            try:
                res = await client.get(url, params=params)
                res.raise_for_status()
                return res.json()
            except (httpx.HTTPError, ValueError):
                if attempt:
                    raise
                await asyncio.sleep(0.2)


async def _soil(lat, lon):
    raw = await asyncio.to_thread(soil_ingestor.adapter.fetch_point, lat, lon)
    if not raw:
        return None
    parsed = soil_ingestor.adapter.parse_record(raw, datetime.now(timezone.utc))
    return {k: parsed.get(k) for k in ("ph_level", "clay_percent", "organic_carbon_percent", "soil_texture")}


def hargreaves_samani_et0_mm_day(
    *,
    latitude_deg: float,
    day_of_year: int,
    t_min_c: float,
    t_max_c: float,
) -> float | None:
    """Compute FAO-56 Eq. 52 Hargreaves-Samani reference ET0 (mm/day).

    Authoritative fallback when solar radiation, humidity, or wind speed are
    unavailable (Allen et al., 1998, FAO Irrigation and Drainage Paper No. 56,
    Equations 21-25 and Equation 52). Returns None on invalid inputs.
    """
    if not (
        _valid(latitude_deg, -90, 90)
        and isinstance(day_of_year, int)
        and 1 <= day_of_year <= 366
        and _valid(t_min_c, -50, 60)
        and _valid(t_max_c, t_min_c, 60)
    ):
        return None
    phi = math.radians(latitude_deg)
    dr = 1.0 + 0.033 * math.cos(2.0 * math.pi * day_of_year / 365.0)
    delta = 0.409 * math.sin(2.0 * math.pi * day_of_year / 365.0 - 1.39)
    tan_prod = -math.tan(phi) * math.tan(delta)
    # Clamp strictly to [-1, 1] for polar edge cases.
    ws = math.acos(max(-1.0, min(1.0, tan_prod)))
    g_sc = 0.0820  # MJ m-2 min-1 (FAO-56 solar constant)
    ra_mj = (24.0 * 60.0 / math.pi) * g_sc * dr * (
        ws * math.sin(phi) * math.sin(delta)
        + math.cos(phi) * math.cos(delta) * math.sin(ws)
    )
    ra_mm = ra_mj / 2.45  # Convert MJ m-2 day-1 to equivalent evaporation mm/day
    t_mean = 0.5 * (t_min_c + t_max_c)
    et0 = 0.0023 * (t_mean + 17.8) * math.sqrt(max(0.0, t_max_c - t_min_c)) * ra_mm
    if not _valid(et0, 0, 50):
        return None
    return round(et0, 2)


async def _nasa_power_weather_fallback(lat: float, lon: float) -> dict | None:
    """Fallback to NASA POWER AG monthly climatology (T2M, T2M_MIN, T2M_MAX, GWETTOP)
    plus FAO-56 Eq. 52 ET0 when Open-Meteo is unavailable or missing topsoil moisture.
    Explicitly marked `is_climatology_fallback=True` so callers never present it as live.
    """
    day = today_ist()
    month_keys = ("JAN", "FEB", "MAR", "APR", "MAY", "JUN",
                  "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")
    m_key = month_keys[day.month - 1]
    raw = await _json(
        "https://power.larc.nasa.gov/api/temporal/climatology/point",
        {
            "latitude": lat,
            "longitude": lon,
            "parameters": "T2M,T2M_MIN,T2M_MAX,GWETTOP",
            "community": "AG",
            "format": "JSON",
        },
    )
    params = raw["properties"]["parameter"]
    t_mean = params.get("T2M", {}).get(m_key)
    t_min = params.get("T2M_MIN", {}).get(m_key)
    t_max = params.get("T2M_MAX", {}).get(m_key)
    moisture = params.get("GWETTOP", {}).get(m_key)
    if not _valid(t_mean, -50, 60) or not _valid(moisture, 0, 1):
        return None
    et0 = None
    if _valid(t_min, -50, 60) and _valid(t_max, t_min, 60):
        et0 = hargreaves_samani_et0_mm_day(
            latitude_deg=lat,
            day_of_year=day.timetuple().tm_yday,
            t_min_c=float(t_min),
            t_max_c=float(t_max),
        )
    return {
        "daily_temperature_c": (
            {day.isoformat(): [float(t_min), float(t_max)]}
            if _valid(t_min, -50, 60) and _valid(t_max, t_min, 60)
            else {}
        ),
        "temperature_c": float(t_mean),
        "topsoil_m3_m3": float(moisture),
        "et0_mm": et0,
        "et0_method": "FAO56_HARGREAVES_SAMANI" if et0 is not None else None,
        "source": "NASA_POWER_CLIMATOLOGY",
        "is_climatology_fallback": True,
        "time": day.isoformat(),
    }


async def _weather(lat, lon):
    day = today_ist()
    try:
        # Reserve part of the eight-second cache deadline for the fallback.
        raw = await asyncio.wait_for(_json(settings.OPEN_METEO_FORECAST_URL, {
            "latitude": lat, "longitude": lon, "timezone": "Asia/Kolkata", "forecast_days": 7,
            "current": "temperature_2m,soil_moisture_0_to_1cm",
            "daily": "et0_fao_evapotranspiration,temperature_2m_min,temperature_2m_max",
        }), timeout=4)
        current = raw["current"]
        daily = raw["daily"]
        if daily["time"][0] == day.isoformat() and current["time"][:10] == day.isoformat():
            temperatures = {
                stamp: [low, high]
                for stamp, low, high in zip(daily["time"], daily.get("temperature_2m_min") or [],
                                            daily.get("temperature_2m_max") or [])
                if _valid(low, -50, 60) and _valid(high, low, 60)
            }
            et0 = (daily.get("et0_fao_evapotranspiration") or [None])[0]
            et0_method = "OPEN_METEO_FAO56_PM"
            if not _valid(et0, 0, 50) and day.isoformat() in temperatures:
                low, high = temperatures[day.isoformat()]
                et0 = hargreaves_samani_et0_mm_day(
                    latitude_deg=lat,
                    day_of_year=day.timetuple().tm_yday,
                    t_min_c=float(low),
                    t_max_c=float(high),
                )
                et0_method = "FAO56_HARGREAVES_SAMANI" if et0 is not None else None

            moisture = current.get("soil_moisture_0_to_1cm")
            moisture_source = "OPEN_METEO"
            if not _valid(moisture, 0, 1):
                try:
                    fb = await asyncio.wait_for(_nasa_power_weather_fallback(lat, lon), timeout=3)
                    if fb and _valid(fb.get("topsoil_m3_m3"), 0, 1):
                        moisture = fb["topsoil_m3_m3"]
                        moisture_source = "NASA_POWER_GWETTOP"
                except (asyncio.TimeoutError, httpx.HTTPError, ValueError, KeyError, TypeError):
                    pass

            return dict(
                daily_temperature_c=temperatures,
                temperature_c=current.get("temperature_2m"),
                topsoil_m3_m3=moisture,
                et0_mm=et0,
                et0_method=et0_method,
                moisture_source=moisture_source,
                source="OPEN_METEO",
                is_climatology_fallback=False,
                time=current["time"],
            )
    except (asyncio.TimeoutError, httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        pass

    return await _nasa_power_weather_fallback(lat, lon)


async def _rain(lat, lon):
    raw = await _json("https://power.larc.nasa.gov/api/temporal/climatology/point", {
        "latitude": lat, "longitude": lon, "parameters": "PRECTOTCORR", "community": "AG", "format": "JSON",
    })
    daily = raw["properties"]["parameter"]["PRECTOTCORR"]["ANN"]
    if raw["parameters"]["PRECTOTCORR"]["units"] != "mm/day" or not _valid(daily, 0, 100):
        return None
    return {"annual_rainfall_mm": round(daily * 365.25, 1)}


def _prices(state, district):
    items = AgmarknetFetcher(timeout_seconds=4, max_retries=2).fetch_live_mandi_prices(
        state=state, district=district, allow_archive_fallback=False)
    found = set()
    for item in items:
        row = validate_market_record(item, today=today_ist()).normalized
        if (row and row["validation_status"] == "VALID" and row["is_live"]
                and row["observation_date"] == today_ist() and row["district"].casefold() == district.casefold()
                and row["state"].casefold() == state.casefold()):
            found.add(row["commodity_name"].casefold())
    return sorted(found)


def _valid(value, low, high):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and low <= value <= high


def build_energy_coupled_knowledge_base(*, soil, weather, nasa, fuel, market, state, day, requested_season=None):
    """Keep agronomic screening separate from spot-market and transport freshness checks."""
    soil, weather, nasa, fuel = soil or {}, weather or {}, nasa or {}, fuel or {}
    season = "KHARIF" if 6 <= day.month <= 9 else "ZAID" if 3 <= day.month <= 5 else "RABI"
    season = (requested_season or "").strip().upper() or season
    checks = {
        "soil_ph": _valid(soil.get("ph_level"), 0, 14),
        "clay": _valid(soil.get("clay_percent"), 0, 100),
        "organic_carbon": _valid(soil.get("organic_carbon_percent"), 0, 100),
        "temperature": _valid(weather.get("temperature_c"), -10, 60),
        "moisture": _valid(weather.get("topsoil_m3_m3"), 0, 1),
        "et0": _valid(weather.get("et0_mm"), 0, 50),
        "rainfall": _valid(nasa.get("annual_rainfall_mm"), 0, 36525),
        "diesel": fuel.get("effective_date") == day.isoformat() and _valid(fuel.get("diesel_rate_per_liter"), 1, 1000),
        "omc_source": fuel.get("official") is True,
        "agmarknet": bool(market),
    }
    missing = [k for k, ok in checks.items() if not ok]
    agronomic_checks = ("soil_ph", "clay", "organic_carbon", "temperature", "moisture", "et0", "rainfall")
    agronomic_missing = [key for key in agronomic_checks if not checks[key]]
    non_blocking_missing = [key for key in ("diesel", "omc_source", "agmarknet") if not checks[key]]
    market_names = {
        profile.canonical_market_name.casefold()
        for name in market or ()
        if (profile := agricultural_data_service.get_crop_profile(name))
    }
    eligible: list[str] = []
    seasonal_candidates: list[str] = []
    market_unmatched: list[str] = []
    excluded: dict[str, str] = {}
    seasonal_details: dict[str, dict] = {}
    state_name = (state or "").casefold()

    for crop in agricultural_data_service.list_supported_crops():
        windows = KAU_ICAR_SUPPLEMENTAL_METADATA.get(crop.crop_id, {}).get("seasons", [])
        compatible = {
            "KHARIF": {"KHARIF", "VIRIPPU"},
            "RABI": {"RABI", "MUNDAKAN", "PUNCHA"},
            "ZAID": {"ZAID", "SUMMER", "PUNCHA"},
        }.get(season, {season})
        window = next(
            (
                candidate
                for candidate in windows
                if state_name and state_name in candidate.region.casefold()
                and (
                    (
                        (season in {"ALL_SEASON", "ANNUAL", "ALL"} or candidate.season_name in compatible)
                        and day.month in (candidate.planting_months or ())
                    )
                    or (
                        candidate.season_name == "ALL_SEASON"
                        and (
                            not candidate.planting_months
                            or day.month in candidate.planting_months
                        )
                    )
                )
            ),
            None,
        )
        if window is None:
            excluded[crop.crop_id] = (
                "location" if not state_name else
                "region" if not any(state_name in w.region.casefold() for w in windows)
                else "sowing_window"
            )
        elif checks["soil_ph"] and not crop.ph_tolerable[0] <= soil["ph_level"] <= crop.ph_tolerable[1]:
            excluded[crop.crop_id] = "soil_ph"
        elif checks["temperature"] and not crop.temp_tolerable_c[0] <= weather["temperature_c"] <= crop.temp_tolerable_c[1]:
            excluded[crop.crop_id] = "temperature"
        else:
            # A seasonal possibility is not a verified profit estimate or a
            # claim that every crop-specific agronomic condition has passed.
            seasonal_candidates.append(crop.crop_id)
            seasonal_details[crop.crop_id] = {
                "crop_name": crop.crop_name,
                "region": window.region,
                "window": window.season_name,
                "source": window.source,
                "notes": window.notes,
                "as_of": day.isoformat(),
                "source_type": "regional_calendar",
                "verification_status": "LOCAL_REVIEW_REQUIRED",
                "planting_months": list(window.planting_months or ()),
                "temperature_unit": "C",
                "ph_unit": "pH",
                "ph_range": list(crop.ph_tolerable) if checks["soil_ph"] else None,
                "temperature_range_c": list(crop.temp_tolerable_c)
                if checks["temperature"]
                else None,
            }
            if not (
                market_names
                & {crop.crop_name.casefold(), crop.canonical_market_name.casefold()}
            ):
                market_unmatched.append(crop.crop_id)
            # Financial services enforce price, yield, and cost gates. A same-day
            # mandi quote or diesel reading is contextual evidence, not a blanket
            # prerequisite when valid historical evidence may still be available.
            if not agronomic_missing:
                eligible.append(crop.crop_id)

    return {
        "season": season,
        "missing": missing,
        "agronomic_missing": agronomic_missing,
        "blocking_missing": agronomic_missing,
        "non_blocking_missing": non_blocking_missing,
        "eligible": eligible,
        "seasonal_candidates": seasonal_candidates,
        "seasonal_details": seasonal_details,
        "market_unmatched_candidates": market_unmatched,
        "excluded": excluded,
        "soilgrids": soil,
        "open_meteo": weather,
        "nasa_power": nasa,
        "fuel": fuel,
        "agmarknet": market or [],
    }


def screening_soil(grid, resolved):
    """Prefer plot tests, then live and cached plot grid values. Keep source data separate."""
    values = dict(grid or {})
    sources = {}
    if not resolved or resolved.get("status") != "AVAILABLE" or not resolved.get("is_plot_specific"):
        return values, sources
    kind = resolved.get("source_classification")
    if kind == "FARMER_LABORATORY" and not is_current_lab_date(resolved.get("observation_date")):
        return values, sources
    if kind not in {"FARMER_LABORATORY", "SOILGRIDS_SPATIAL_ESTIMATE"}:
        return values, sources
    for key, maximum in (("ph_level", 14), ("organic_carbon_percent", 100), ("clay_percent", 100)):
        value = resolved.get(key)
        if _valid(value, 0, maximum) and (kind == "FARMER_LABORATORY" or not _valid(values.get(key), 0, maximum)):
            values[key] = value
            sources[key] = kind
    if not values.get("soil_texture") and resolved.get("soil_texture"):
        values["soil_texture"] = resolved["soil_texture"]
        sources["soil_texture"] = kind
    return values, sources


async def collect_telemetry(latitude, longitude, state, district, official_fuel=None, current_market=(), season=None,
                            resolved_soil=None):
    day = today_ist()
    if latitude is None or longitude is None or not state or not district or settings.ENVIRONMENT in ("test", "testing"):
        soil = weather = nasa = fuel = market = None
        state = state or ""
    else:
        point = (round(latitude, 4), round(longitude, 4))
        region = (state, district, day)
        results = await asyncio.gather(
            cached(("soil", point), 86400, lambda: _soil(*point)),
            cached(("weather", day, point), 900, lambda: _weather(*point)),
            cached(("rain", point), 86400, lambda: _rain(*point)),
            cached(("fuel", region), 900, lambda: regional_rates(district, state)),
            cached(("market", region), 900, lambda: asyncio.to_thread(_prices, state, district)),
            return_exceptions=True,
        )
        soil, weather, nasa, fuel, market = [None if isinstance(v, BaseException) else v for v in results]
    effective, sources = screening_soil(soil, resolved_soil)
    result = build_energy_coupled_knowledge_base(soil=effective, weather=weather, nasa=nasa,
                                               fuel=official_fuel or fuel, market=sorted(set(market or ()) | set(current_market)),
                                               state=state, day=day, requested_season=season)
    if sources:
        result["screening_soil"] = effective
        result["screening_soil_sources"] = sources
        if "FARMER_LABORATORY" in sources.values():
            result["soilgrids"] = soil or {}
    return result
