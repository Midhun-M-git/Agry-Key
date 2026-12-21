"""Deterministic normalization and deduplication helpers for agricultural datasets."""

import hashlib
import re
from datetime import date, datetime, timedelta, timezone
from typing import Any, Optional, Tuple

from app.intelligence.constants import (
    COMMODITY_ALIASES,
    DISTRICT_EXACT_ALIASES,
    DataQuality,
    STATE_EXACT_ALIASES,
    VALID_COST_UNITS,
    VALID_PRICE_UNITS,
)


def normalize_whitespace(value: Optional[str]) -> str:
    if not value:
        return ""
    return " ".join(str(value).strip().split())


def normalize_district_name(raw_district: Optional[str]) -> str:
    clean = normalize_whitespace(raw_district)
    if not clean:
        return ""
    clean = re.sub(r"\bdistrict\b", "", clean, flags=re.IGNORECASE).strip()
    if not clean:
        return ""
    exact = DISTRICT_EXACT_ALIASES.get(clean.lower())
    if exact:
        return exact
    return clean.title()


def normalize_state_name(raw_state: Optional[str]) -> str:
    clean = normalize_whitespace(raw_state)
    if not clean:
        return ""
    exact = STATE_EXACT_ALIASES.get(clean.lower())
    if exact:
        return exact
    return clean.title()


def normalize_market_name(raw_market: Optional[str]) -> str:
    clean = normalize_whitespace(raw_market)
    return clean


def normalize_commodity_name(raw_commodity: Optional[str]) -> str:
    clean = normalize_whitespace(raw_commodity)
    if not clean:
        return ""
    alias = COMMODITY_ALIASES.get(clean.lower())
    if alias:
        return alias
    return clean


def normalize_price_unit(raw_unit: Optional[str]) -> Optional[str]:
    clean = normalize_whitespace(raw_unit).lower()
    if not clean:
        return "quintal"
    return VALID_PRICE_UNITS.get(clean)


def normalize_cost_unit(raw_unit: Optional[str]) -> Optional[str]:
    clean = normalize_whitespace(raw_unit).lower()
    if not clean:
        return None
    return VALID_COST_UNITS.get(clean)


def parse_observation_date(raw_date: Any) -> Optional[date]:
    """Parses dates in YYYY-MM-DD, DD/MM/YYYY, DD-MM-YYYY, or ISO datetime formats."""
    if raw_date is None:
        return None
    if isinstance(raw_date, datetime):
        return raw_date.date()
    if isinstance(raw_date, date):
        return raw_date

    text = normalize_whitespace(str(raw_date))
    if not text:
        return None

    # Handle ISO datetime strings like 2026-10-28T00:00:00Z
    if "T" in text and len(text) >= 10:
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            pass

    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d %b %Y", "%d-%b-%Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def parse_fetched_at(raw_dt: Any, fallback_now: Optional[datetime] = None) -> Tuple[datetime, bool]:
    """
    Parses a collection timestamp cleanly without crashing when missing.
    Returns (utc_datetime, was_missing).
    """
    now = fallback_now or datetime.now(timezone.utc)
    if raw_dt is None or (isinstance(raw_dt, str) and not raw_dt.strip()):
        return now, True
    if isinstance(raw_dt, datetime):
        dt = raw_dt if raw_dt.tzinfo is not None else raw_dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc), False
    try:
        dt = datetime.fromisoformat(str(raw_dt).strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc), False
    except ValueError:
        return now, True


def _sha256_key(*parts: Any) -> str:
    joined = "|".join(normalize_whitespace(str(p or "")).lower() for p in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def build_market_dedupe_key(
    source: str,
    commodity: str,
    market: str,
    variety: Optional[str],
    grade: Optional[str],
    observation_date: date,
) -> str:
    return _sha256_key(
        source,
        commodity,
        market,
        variety or "standard",
        grade or "faq",
        observation_date.isoformat(),
    )


def build_weather_dedupe_key(
    district: str,
    observation_date: date,
    observation_type: str,
    latitude: float,
    longitude: float,
    spatial_precision: str,
) -> str:
    coord_sig = f"{round(latitude, 3)}_{round(longitude, 3)}"
    return _sha256_key(
        district,
        observation_date.isoformat(),
        observation_type,
        coord_sig,
        spatial_precision,
    )


def build_cost_dedupe_key(
    crop: str,
    cost_category: str,
    unit: str,
    district: str,
    effective_date: date,
    source: str,
    season: Optional[str] = None,
    effective_from: Optional[date] = None,
    effective_to: Optional[date] = None,
) -> str:
    parts = [crop, cost_category, unit, district, effective_date.isoformat(), source]
    if season:
        parts.append(season)
    if effective_to or (effective_from and effective_from != effective_date):
        parts.extend([(effective_from or effective_date).isoformat(), effective_to.isoformat() if effective_to else ""])
    return _sha256_key(*parts)


def compute_market_data_quality(
    is_live: bool,
    observation_date: Optional[date],
    fetched_at: Optional[datetime],
    stale_hours: int = 48,
    today: Optional[date] = None,
) -> DataQuality:
    """
    Truthfully assigns LIVE, HISTORICAL, or STALE without ever labeling fallback/old data as LIVE.
    """
    ref_today = today or datetime.now(timezone.utc).date()
    now_utc = datetime.now(timezone.utc)

    if not is_live:
        if observation_date and (ref_today - observation_date).days > 14:
            return DataQuality.STALE
        return DataQuality.HISTORICAL

    # Even if fetched from a live API, an old observation_date or aged fetch becomes STALE / HISTORICAL
    if observation_date is not None and (ref_today - observation_date).days > 7:
        return DataQuality.HISTORICAL

    if fetched_at is not None:
        f_utc = fetched_at if fetched_at.tzinfo is not None else fetched_at.replace(tzinfo=timezone.utc)
        if f_utc > now_utc or (now_utc - f_utc) > timedelta(hours=stale_hours):
            return DataQuality.STALE

    return DataQuality.LIVE

