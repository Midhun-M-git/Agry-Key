"""Data validation and statistical outlier detection (IQR & MAD) for Phase 1."""

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import statistics
from typing import Any, Dict, List, Optional

from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.processing.normalizer import (
    compute_market_data_quality,
    normalize_commodity_name,
    normalize_cost_unit,
    normalize_district_name,
    normalize_market_name,
    normalize_price_unit,
    normalize_state_name,
    parse_fetched_at,
    parse_observation_date,
)


@dataclass
class ValidationResult:
    status: ValidationStatus
    reasons: List[str] = field(default_factory=list)
    normalized: Optional[Dict[str, Any]] = None


def _safe_decimal(val: Any) -> Optional[Decimal]:
    if val is None or val == "":
        return None
    try:
        return Decimal(str(val).strip())
    except (InvalidOperation, ValueError, TypeError):
        return None


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        return float(val)
    except (ValueError, TypeError):
        return None


def detect_price_outlier(
    value: float,
    historical_values: Optional[List[float]],
) -> Optional[str]:
    """
    Detects statistical anomalies using IQR and Median Absolute Deviation (MAD).
    Returns an explanation string if flagged, or None if within historical bounds.
    Requires >= 5 historical points so small samples do not trigger spurious flags.
    """
    if not historical_values:
        return None
    clean_hist = sorted(float(x) for x in historical_values if x is not None and float(x) > 0)
    if len(clean_hist) < 5:
        return None

    reasons: List[str] = []

    # 1. Interquartile Range (IQR) check
    n = len(clean_hist)
    q1 = statistics.median(clean_hist[: n // 2])
    q3 = statistics.median(clean_hist[(n + 1) // 2 :])
    iqr = q3 - q1
    if iqr > 0:
        lower_iqr = q1 - 1.5 * iqr
        upper_iqr = q3 + 1.5 * iqr
        if value < lower_iqr or value > upper_iqr:
            reasons.append(
                f"IQR outlier ({value:.2f} outside [{lower_iqr:.2f}, {upper_iqr:.2f}])"
            )

    # 2. Median Absolute Deviation (MAD) modified Z-score check
    med = statistics.median(clean_hist)
    abs_devs = [abs(x - med) for x in clean_hist]
    mad = statistics.median(abs_devs)
    if mad > 0:
        mod_z = 0.6745 * abs(value - med) / mad
        if mod_z > 3.5:
            reasons.append(f"MAD outlier (|z|={mod_z:.2f} > 3.5, median={med:.2f})")

    if reasons:
        return "; ".join(reasons)
    return None


def validate_market_record(
    raw: Dict[str, Any],
    historical_modal_prices: Optional[List[float]] = None,
    stale_hours: int = 48,
    today: Optional[date] = None,
) -> ValidationResult:
    """
    Validates and normalizes a raw market price observation.
    Invalid schema/units/negative prices are REJECTED; price outliers are FLAGGED (retained for review).
    """
    reasons: List[str] = []
    ref_today = today or datetime.now(timezone.utc).date()

    commodity = normalize_commodity_name(raw.get("commodity_name") or raw.get("commodity") or raw.get("crop"))
    district = normalize_district_name(raw.get("district"))
    state = normalize_state_name(raw.get("state"))
    mandi = normalize_market_name(raw.get("mandi_name") or raw.get("market") or raw.get("mandi"))
    variety = normalize_market_name(raw.get("variety")) or None
    grade = normalize_market_name(raw.get("grade")) or None
    source = normalize_market_name(raw.get("official_source") or raw.get("source"))

    if not commodity:
        reasons.append("Missing commodity_name")
    if not district:
        reasons.append("Missing district")
    if not mandi:
        reasons.append("Missing mandi_name/market")
    if not source:
        reasons.append("Missing official_source/source")

    unit = normalize_price_unit(raw.get("price_unit") or raw.get("unit"))
    if unit is None:
        reasons.append(f"Invalid or unsupported price_unit: {raw.get('price_unit') or raw.get('unit')}")

    obs_date = parse_observation_date(
        raw.get("observation_date") or raw.get("arrival_date") or raw.get("date")
    )
    arrival_date = parse_observation_date(raw.get("arrival_date")) or obs_date
    if obs_date is None:
        reasons.append("Missing or invalid observation_date/arrival_date")
    elif obs_date > (ref_today + timedelta(days=1)):
        reasons.append(f"Future observation_date rejected: {obs_date.isoformat()}")

    modal_dec = _safe_decimal(raw.get("modal_price") if raw.get("modal_price") is not None else raw.get("price"))
    min_dec = _safe_decimal(raw.get("min_price") if raw.get("min_price") is not None else raw.get("minimum_price"))
    max_dec = _safe_decimal(raw.get("max_price") if raw.get("max_price") is not None else raw.get("maximum_price"))

    if modal_dec is None or modal_dec <= Decimal("0"):
        reasons.append(f"Invalid non-positive modal_price: {raw.get('modal_price')}")

    if min_dec is not None and min_dec <= Decimal("0"):
        reasons.append(f"Invalid non-positive min_price: {min_dec}")
    if max_dec is not None and max_dec <= Decimal("0"):
        reasons.append(f"Invalid non-positive max_price: {max_dec}")

    if reasons:
        return ValidationResult(status=ValidationStatus.REJECTED, reasons=reasons, normalized=None)

    assert modal_dec is not None and obs_date is not None and unit is not None

    # Default min/max to modal only internally for non-null DB schema if omitted, OR keep min/max checks
    effective_min = min_dec if min_dec is not None else modal_dec
    effective_max = max_dec if max_dec is not None else modal_dec

    if effective_min > effective_max:
        return ValidationResult(
            status=ValidationStatus.REJECTED,
            reasons=[f"min_price ({effective_min}) exceeds max_price ({effective_max})"],
            normalized=None,
        )

    flag_reasons: List[str] = []
    if modal_dec < effective_min or modal_dec > effective_max:
        flag_reasons.append(
            f"modal_price ({modal_dec}) outside [min={effective_min}, max={effective_max}]"
        )

    arrival_qty = _safe_float(raw.get("arrival_quantity"))
    if arrival_qty is not None and arrival_qty < 0:
        return ValidationResult(
            status=ValidationStatus.REJECTED,
            reasons=[f"Negative arrival_quantity: {arrival_qty}"],
            normalized=None,
        )

    fetched_at, was_missing_fetched_at = parse_fetched_at(raw.get("fetched_at"))
    if was_missing_fetched_at:
        flag_reasons.append("Missing fetched_at in source payload; populated ingestion collection timestamp")

    outlier_reason = detect_price_outlier(float(modal_dec), historical_modal_prices)
    if outlier_reason:
        flag_reasons.append(outlier_reason)

    is_live = bool(raw.get("is_live", False))
    explicit_quality = raw.get("data_quality")
    if explicit_quality and explicit_quality in {q.value for q in DataQuality}:
        data_quality = DataQuality(explicit_quality)
    else:
        data_quality = compute_market_data_quality(
            is_live=is_live,
            observation_date=obs_date,
            fetched_at=fetched_at,
            stale_hours=stale_hours,
            today=ref_today,
        )

    status = ValidationStatus.FLAGGED if flag_reasons else ValidationStatus.VALID
    normalized = {
        "commodity_name": commodity,
        "sector": (raw.get("sector") or "CROP").strip().upper(),
        "state": state or "Unknown",
        "district": district,
        "mandi_name": mandi,
        "variety": variety,
        "grade": grade,
        "arrival_date": arrival_date,
        "observation_date": obs_date,
        "arrival_quantity": arrival_qty,
        "arrival_unit": normalize_market_name(raw.get("arrival_unit")) or ("tonnes" if arrival_qty is not None else None),
        "modal_price": modal_dec.quantize(Decimal("0.01")),
        "min_price": effective_min.quantize(Decimal("0.01")),
        "max_price": effective_max.quantize(Decimal("0.01")),
        "price_unit": unit,
        "official_source": source,
        "source_id": raw.get("source_id"),
        "data_quality": data_quality.value,
        "validation_status": status.value,
        "validation_notes": "; ".join(flag_reasons) if flag_reasons else None,
        "is_live": is_live and data_quality == DataQuality.LIVE,
        "fetched_at": fetched_at,
    }
    return ValidationResult(status=status, reasons=flag_reasons, normalized=normalized)


def validate_weather_record(raw: Dict[str, Any]) -> ValidationResult:
    """Validates daily weather observations against domain-specific meteorological limits."""
    reasons: List[str] = []
    flag_reasons: List[str] = []

    obs_date = parse_observation_date(raw.get("observation_date") or raw.get("date"))
    if obs_date is None:
        reasons.append("Missing or invalid observation_date")

    district = normalize_district_name(raw.get("district"))
    state = normalize_state_name(raw.get("state"))
    if not district:
        reasons.append("Missing district")

    lat = _safe_float(raw.get("latitude"))
    lng = _safe_float(raw.get("longitude"))
    if lat is None or not (-90.0 <= lat <= 90.0):
        reasons.append(f"Invalid latitude: {raw.get('latitude')}")
    if lng is None or not (-180.0 <= lng <= 180.0):
        reasons.append(f"Invalid longitude: {raw.get('longitude')}")

    rainfall = _safe_float(raw.get("rainfall_mm"))
    temp_max = _safe_float(raw.get("temp_max_c"))
    temp_min = _safe_float(raw.get("temp_min_c"))
    temp_mean = _safe_float(raw.get("temp_mean_c"))
    humidity = _safe_float(raw.get("relative_humidity_pct"))
    wind = _safe_float(raw.get("wind_speed_max_kmh"))
    solar = _safe_float(raw.get("solar_radiation_mj_m2"))
    et0 = _safe_float(raw.get("et0_evapotranspiration_mm"))
    soil_m = _safe_float(raw.get("soil_moisture_0_to_7cm"))

    if rainfall is not None and rainfall < 0:
        reasons.append(f"Negative rainfall_mm: {rainfall}")
    if humidity is not None and not (0.0 <= humidity <= 100.0):
        reasons.append(f"Humidity out of [0, 100]: {humidity}")
    if wind is not None and wind < 0:
        reasons.append(f"Negative wind_speed_max_kmh: {wind}")
    if solar is not None and solar < 0:
        reasons.append(f"Negative solar_radiation_mj_m2: {solar}")
    if et0 is not None and et0 < 0:
        reasons.append(f"Negative et0_evapotranspiration_mm: {et0}")
    if soil_m is not None and not (0.0 <= soil_m <= 1.0):
        reasons.append(f"Soil moisture out of [0, 1] m3/m3: {soil_m}")
    if temp_min is not None and temp_max is not None and temp_min > temp_max:
        reasons.append(f"temp_min_c ({temp_min}) exceeds temp_max_c ({temp_max})")
    if temp_max is not None and (temp_max < -30.0 or temp_max > 55.0):
        reasons.append(f"Impossible temp_max_c: {temp_max}")
    if temp_min is not None and (temp_min < -40.0 or temp_min > 50.0):
        reasons.append(f"Impossible temp_min_c: {temp_min}")

    if reasons:
        return ValidationResult(status=ValidationStatus.REJECTED, reasons=reasons, normalized=None)

    if rainfall is not None and rainfall > 400.0:
        flag_reasons.append(f"Extreme daily rainfall event ({rainfall} mm) flagged for verification")

    fetched_at, _ = parse_fetched_at(raw.get("fetched_at"))
    status = ValidationStatus.FLAGGED if flag_reasons else ValidationStatus.VALID
    normalized = {
        "state": state or "Unknown",
        "district": district,
        "latitude": float(lat),
        "longitude": float(lng),
        "spatial_precision": raw.get("spatial_precision") or "DISTRICT_CENTROID",
        "observation_date": obs_date,
        "observation_type": raw.get("observation_type") or "HISTORICAL_DAILY",
        "rainfall_mm": rainfall,
        "temp_max_c": temp_max,
        "temp_min_c": temp_min,
        "temp_mean_c": temp_mean,
        "relative_humidity_pct": humidity,
        "wind_speed_max_kmh": wind,
        "solar_radiation_mj_m2": solar,
        "et0_evapotranspiration_mm": et0,
        "soil_moisture_0_to_7cm": soil_m,
        "source_name": raw.get("source_name") or "Open-Meteo",
        "data_quality": raw.get("data_quality") or DataQuality.HISTORICAL.value,
        "validation_status": status.value,
        "validation_notes": "; ".join(flag_reasons) if flag_reasons else None,
        "fetched_at": fetched_at,
    }
    return ValidationResult(status=status, reasons=flag_reasons, normalized=normalized)


def validate_cost_record(raw: Dict[str, Any]) -> ValidationResult:
    """Validates cultivation cost observations without mixing incompatible units."""
    reasons: List[str] = []

    crop = normalize_commodity_name(raw.get("crop") or raw.get("crop_name"))
    category = normalize_market_name(raw.get("cost_category")).lower()
    district = normalize_district_name(raw.get("district"))
    state = normalize_state_name(raw.get("state"))
    source = normalize_market_name(raw.get("source"))
    unit = normalize_cost_unit(raw.get("unit"))
    eff_date = parse_observation_date(raw.get("effective_date") or raw.get("effective_from"))
    start = parse_observation_date(raw.get("effective_from") or raw.get("effective_date"))
    end = parse_observation_date(raw.get("effective_to"))
    if start is None or (raw.get("effective_to") not in (None, "") and end is None):
        reasons.append("Invalid cost validity date")
    elif end is not None and end < start:
        reasons.append("effective_to precedes effective_from")
    amount_dec = _safe_decimal(raw.get("amount"))

    if not crop:
        reasons.append("Missing crop")
    if not category:
        reasons.append("Missing cost_category")
    if not district:
        reasons.append("Missing district")
    if not source:
        reasons.append("Missing source")
    if unit is None:
        reasons.append(f"Invalid or unsupported cost unit: {raw.get('unit')}")
    if eff_date is None:
        reasons.append("Missing or invalid effective_date")
    if amount_dec is None or amount_dec < Decimal("0"):
        reasons.append(f"Invalid negative/missing cost amount: {raw.get('amount')}")

    if reasons:
        return ValidationResult(status=ValidationStatus.REJECTED, reasons=reasons, normalized=None)

    assert amount_dec is not None and eff_date is not None and unit is not None
    fetched_at, was_missing = parse_fetched_at(raw.get("fetched_at"))
    flag_reasons: List[str] = []
    if was_missing:
        flag_reasons.append("Missing fetched_at; populated collection timestamp")

    dq = raw.get("data_quality") or DataQuality.HISTORICAL.value
    if dq not in {q.value for q in DataQuality}:
        dq = DataQuality.HISTORICAL.value

    raw_season = normalize_market_name(raw.get("season"))
    season = raw_season.upper() if raw_season else None

    status = ValidationStatus.FLAGGED if flag_reasons else ValidationStatus.VALID
    normalized = {
        "crop": crop,
        "cost_category": category,
        "amount": amount_dec.quantize(Decimal("0.01")),
        "unit": unit,
        "state": state or "Unknown",
        "district": district,
        "season": season,
        "effective_date": eff_date,
        "effective_from": start,
        "effective_to": end,
        "source": source,
        "data_quality": dq,
        "validation_status": status.value,
        "validation_notes": "; ".join(flag_reasons) if flag_reasons else None,
        "fetched_at": fetched_at,
    }
    return ValidationResult(status=status, reasons=flag_reasons, normalized=normalized)

