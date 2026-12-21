"""Observation eligibility shared by market display, reconciliation and learning."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import func

from app.intelligence.constants import ValidationStatus, VALID_PRICE_UNITS
from app.models.economics import MarketPriceTrend as M

IST = timezone(timedelta(hours=5, minutes=30))


def today_ist():
    return datetime.now(IST).date()


def market_evidence():
    return (
        M.validation_status == ValidationStatus.VALID.value,
        # Valid official observations remain useful as historical evidence;
        # recency is evaluated separately wherever a live quote is required.
        M.observation_date <= today_ist(),
        # Reject clock-skewed imports before ranking so they cannot hide a valid quote.
        M.fetched_at <= datetime.now(timezone.utc),
        M.modal_price > 0,
        M.price_unit.in_(set(VALID_PRICE_UNITS.values())),
        func.length(func.trim(M.official_source)) > 0,
        ~func.lower(M.official_source).like("%benchmark archive%"),
        ~func.lower(M.official_source).like("%demo%"),
        ~func.lower(M.official_source).like("%synthetic%"),
        func.lower(func.coalesce(M.source_id, "")).notin_(["demo_seed", "agmarknet_archive_2026_03_15"]),
    )
