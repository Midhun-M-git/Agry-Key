"""Persist prequential forecast errors as verified actual outcomes arrive."""

from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import math
from statistics import median

from sqlalchemy import and_, func, or_

from app.intelligence.processing.evidence import IST, market_evidence, today_ist
from app.models.economics import MarketPriceTrend
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory


ACTUAL_EVALUATION_VERSION = "target_period_v1"


def target_observation_window(frequency: str, target_date: date) -> tuple[date, date]:
    """Return the full observed period represented by a forecast target label."""
    normalized_frequency = (frequency or "").strip().lower()
    if normalized_frequency == "monthly":
        start = date(target_date.year, target_date.month, 1)
        end = date(target_date.year, target_date.month, monthrange(target_date.year, target_date.month)[1])
        return start, end
    if normalized_frequency == "weekly":
        start = target_date - timedelta(days=target_date.weekday())
        return start, start + timedelta(days=6)
    # Daily targets (and unknown legacy frequencies) are exact-date observations.
    return target_date, target_date


def forecast_issued_before_target_period(
    forecast: PriceForecastHistory, period_start: date
) -> bool:
    """Reject retrospective forecast rows whose creation time is after outcomes began."""
    created_at: datetime | None = forecast.created_at
    if created_at is None:
        return False
    if created_at.tzinfo is None:
        # SQLite returns timezone-aware columns as naive UTC datetimes.
        created_at = created_at.replace(tzinfo=timezone.utc)
    return created_at.astimezone(IST).date() < period_start


def forecast_deduplication_key(forecast: PriceForecastHistory) -> tuple:
    """Identify repeated runs of the same model, scope, origin, and target period."""
    period_start, period_end = target_observation_window(
        forecast.frequency, forecast.target_date
    )
    return (
        forecast.model_version_id,
        (forecast.commodity_name or "").strip().casefold(),
        (forecast.district or "").strip().casefold(),
        (forecast.market_name or "ALL").strip().casefold(),
        (forecast.price_unit or "").strip().casefold(),
        (forecast.frequency or "").strip().casefold(),
        forecast.horizon,
        forecast.origin_date,
        period_start,
        period_end,
    )


def deduplicate_forecasts(
    forecasts: list[PriceForecastHistory],
) -> list[PriceForecastHistory]:
    """Keep the newest forecast per comparison key, preventing repeat-call inflation."""
    def created_order(forecast) -> tuple[float, int]:
        created_at = forecast.created_at
        if created_at is None:
            return float("-inf"), int(forecast.id or 0)
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        return created_at.timestamp(), int(forecast.id or 0)

    unique = {}
    for forecast in sorted(forecasts, key=created_order, reverse=True):
        unique.setdefault(forecast_deduplication_key(forecast), forecast)
    return list(unique.values())


def aggregate_observed_price(rows: list[MarketPriceTrend]) -> float | None:
    """Aggregate period observations like the forecaster's input-series builder."""
    observations: list[tuple[float, float | None]] = []
    for row in rows:
        try:
            price = float(row.modal_price)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(price) or price <= 0:
            continue

        arrival = row.arrival_quantity
        try:
            arrival_weight = float(arrival) if arrival is not None else None
        except (TypeError, ValueError, OverflowError):
            arrival_weight = None
        if arrival_weight is not None and (
            not math.isfinite(arrival_weight) or arrival_weight < 0
        ):
            arrival_weight = None
        observations.append((price, arrival_weight))

    if not observations:
        return None

    weights = [weight for _, weight in observations]
    if all(weight is not None for weight in weights) and sum(weights) > 0:
        total_weight = sum(weights)
        aggregate = sum(price * weight for price, weight in observations) / total_weight
    else:
        aggregate = median(price for price, _ in observations)
    return round(float(aggregate), 2)


def market_observation_query(
    db,
    *,
    commodity: str,
    district: str,
    price_unit: str,
    start_date: date | None = None,
    end_date: date | None = None,
    market_name: str | None = None,
):
    """Build one canonical, evidence-gated market query for forecast reconciliation."""
    query = db.query(MarketPriceTrend).filter(
        func.lower(func.trim(MarketPriceTrend.commodity_name))
        == (commodity or "").strip().lower(),
        func.lower(func.trim(MarketPriceTrend.district))
        == (district or "").strip().lower(),
        func.lower(func.trim(MarketPriceTrend.price_unit))
        == (price_unit or "").strip().lower(),
        *market_evidence(),
    )
    if start_date is not None:
        query = query.filter(MarketPriceTrend.observation_date >= start_date)
    if end_date is not None:
        query = query.filter(MarketPriceTrend.observation_date <= end_date)
    normalized_market = (market_name or "").strip()
    if normalized_market and normalized_market.upper() != "ALL":
        query = query.filter(
            func.lower(func.trim(MarketPriceTrend.mandi_name))
            == normalized_market.lower()
        )
    return query


def evaluate_matured(db):
    """Persist actual prices only after the forecast's full target period has closed."""
    today = today_ist()
    current_week_start = today - timedelta(days=today.weekday())
    current_month_start = date(today.year, today.month, 1)
    closed_target_period = or_(
        and_(
            PriceForecastHistory.frequency == "monthly",
            PriceForecastHistory.target_date < current_month_start,
        ),
        and_(
            PriceForecastHistory.frequency == "weekly",
            PriceForecastHistory.target_date < current_week_start,
        ),
        and_(
            PriceForecastHistory.frequency == "daily",
            PriceForecastHistory.target_date < today,
        ),
        and_(
            ~PriceForecastHistory.frequency.in_(["monthly", "weekly", "daily"]),
            PriceForecastHistory.target_date < today,
        ),
    )
    candidates = (
        db.query(PriceForecastHistory)
        .join(
            ForecastModelVersion,
            ForecastModelVersion.id == PriceForecastHistory.model_version_id,
        )
        .filter(
            ForecastModelVersion.passed_validation_gate.is_(True),
            closed_target_period,
            PriceForecastHistory.expected_price.isnot(None),
            PriceForecastHistory.status.in_(["AVAILABLE", "EVALUATED"]),
            or_(
                PriceForecastHistory.actual_price.is_(None),
                PriceForecastHistory.actual_evaluation_version.is_(None),
                PriceForecastHistory.actual_evaluation_version != ACTUAL_EVALUATION_VERSION,
            ),
        )
        .order_by(
            PriceForecastHistory.target_date.desc(),
            PriceForecastHistory.created_at.desc(),
            PriceForecastHistory.id.desc(),
        )
        .all()
    )
    pending_by_key = {}
    for forecast in candidates:
        if forecast.origin_date >= forecast.target_date:
            continue
        period_start, period_end = target_observation_window(
            forecast.frequency, forecast.target_date
        )
        if period_end >= today or not forecast_issued_before_target_period(forecast, period_start):
            continue
        pending_by_key.setdefault(forecast_deduplication_key(forecast), []).append(forecast)

    completed = 0
    for pending_group in pending_by_key.values():
        forecast = deduplicate_forecasts(pending_group)[0]
        period_start, period_end = target_observation_window(
            forecast.frequency, forecast.target_date
        )
        model = db.get(ForecastModelVersion, forecast.model_version_id) if forecast.model_version_id else None
        if not model or not model.passed_validation_gate:
            continue

        query = market_observation_query(
            db,
            commodity=forecast.commodity_name,
            district=forecast.district,
            price_unit=forecast.price_unit,
            start_date=period_start,
            end_date=period_end,
            market_name=forecast.market_name,
        )
        actual = aggregate_observed_price(query.all())
        if actual is None:
            continue

        # Mark all repeat requests for this same comparison target together so
        # they cannot be counted as independent outcomes in later jobs.
        for duplicate in pending_group:
            duplicate.actual_price = Decimal(str(actual))
            duplicate.actual_evaluation_version = ACTUAL_EVALUATION_VERSION
            duplicate.status = "EVALUATED"
        completed += 1

    db.commit()
    models = (
        db.query(ForecastModelVersion)
        .filter(ForecastModelVersion.passed_validation_gate.is_(True))
        .all()
    )
    refreshed = 0
    for model in models:
        evaluated = deduplicate_forecasts(
            db.query(PriceForecastHistory)
            .filter(
                PriceForecastHistory.model_version_id == model.id,
                PriceForecastHistory.status == "EVALUATED",
                PriceForecastHistory.actual_evaluation_version == ACTUAL_EVALUATION_VERSION,
                PriceForecastHistory.expected_price.isnot(None),
                PriceForecastHistory.actual_price.isnot(None),
            )
            .all()
        )
        errors = [
            abs(float(forecast.actual_price) - float(forecast.expected_price))
            for forecast in evaluated
        ]
        verified_count = len(errors)
        verified_mae = round(sum(errors) / verified_count, 4) if verified_count else None
        if (
            model.matured_forecasts != verified_count
            or model.observed_mae != verified_mae
        ):
            model.matured_forecasts = verified_count
            model.observed_mae = verified_mae
            refreshed += 1
    db.commit()
    return {"new_actuals": completed, "models_updated": refreshed}
