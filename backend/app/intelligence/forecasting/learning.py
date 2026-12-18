"""Re-evaluate changed district price series without publishing unreviewed models."""
import json
import logging

from sqlalchemy import extract, func

from app.intelligence.forecasting.price_forecaster import (
    MIN_PROMOTION_FOLDS, _weather_dataset_hash, price_forecaster_service,
)
from app.intelligence.processing.evidence import market_evidence
from app.intelligence.processing.feature_builder import (
    load_market_series,
    load_weather_series_for_district,
    select_latest_dense_window_mask,
)
from app.models.economics import MarketPriceTrend as M
from app.models.forecasting import ForecastModelVersion as Version

logger = logging.getLogger(__name__)
MIN_MONTHS = 24
MAX_GAP = 0.20


def market_readiness(db, districts):
    """Count distinct trading months using the same trailing dense window as load_market_series."""
    clean = [d.strip() for d in districts if d and d.strip()]
    if not clean:
        return
    lower_set = [d.lower() for d in clean]
    month = extract("year", M.observation_date) * 12 + extract("month", M.observation_date)
    rows = (db.query(M.district, M.commodity_name, M.price_unit, month)
            .filter(func.lower(M.district).in_(lower_set), *market_evidence())
            .distinct()
            .order_by(M.district, M.commodity_name, M.price_unit, month).all())
    grouped = {}
    for district, commodity, unit, m_idx in rows:
        grouped.setdefault((district, commodity, unit), []).append(int(m_idx))
    for (district, commodity, unit), months in sorted(grouped.items()):
        first, last = months[0], months[-1]
        month_set = set(months)
        flags = [(m in month_set) for m in range(first, last + 1)]
        start_idx = select_latest_dense_window_mask(
            flags,
            min_observations=MIN_MONTHS,
            max_missing_ratio=MAX_GAP,
        )
        window_flags = flags[start_idx:]
        obs_int = sum(1 for flag in window_flags if flag)
        span = len(window_flags)
        yield {"district": district, "commodity": commodity, "unit": unit,
               "months": obs_int, "span": span,
               "ready": obs_int >= MIN_MONTHS and span - obs_int <= MAX_GAP * span}


def training_report(db, districts):
    clean = [d.strip() for d in districts if d and d.strip()]
    lower_to_key = {d.lower(): d for d in clean}
    report = {d: {"series": 0, "ready_series": 0, "longest_observed_months": 0,
                  "versions": {}} for d in clean}
    for scope in market_readiness(db, clean):
        key = lower_to_key.get(str(scope["district"]).strip().lower())
        if key is None:
            continue
        entry = report[key]
        entry["series"] += 1
        entry["ready_series"] += int(scope["ready"])
        entry["longest_observed_months"] = max(entry["longest_observed_months"], scope["months"])
    if lower_to_key:
        for district, status, count in (db.query(Version.district, Version.deployment_status, func.count())
                                        .filter(func.lower(Version.district).in_(list(lower_to_key)), Version.frequency == "monthly")
                                        .group_by(Version.district, Version.deployment_status)):
            key = lower_to_key.get(str(district).strip().lower())
            if key is not None:
                report[key]["versions"][status] = report[key]["versions"].get(status, 0) + int(count)
    for district, entry in report.items():
        if not entry["ready_series"]:
            entry["reason"] = (
                f"{district} eligible months in longest series: {entry['longest_observed_months']}. "
                f"Need {MIN_MONTHS} per commodity/unit with at most {MAX_GAP:.0%} gaps. "
                "Supply an AGMARKNET archive via MARKET_HISTORY_CSV_PATH if live pages are insufficient."
            )
    return {"minimum_observed_months": MIN_MONTHS, "maximum_missing_fraction": MAX_GAP, "districts": report}


def publish_reviewed_price_model(db, version_id):
    """Activate an explicitly reviewed version only while its training data still matches."""
    version = db.get(Version, version_id)
    if not version or version.deployment_status != "VALIDATED" or not version.passed_validation_gate:
        raise ValueError("Select a validated candidate that passed the backtest.")
    # H5: publication requires sufficient walk-forward evidence, not only a
    # passing gate on a handful of folds (promote_model_version enforces the
    # same floor; checked here so the error surfaces as a publish refusal).
    if (version.backtest_folds or 0) < MIN_PROMOTION_FOLDS:
        raise ValueError(
            f"Insufficient walk-forward evidence: {version.backtest_folds or 0} folds "
            "(minimum 6 required). Run training on a longer series."
        )
    series = load_market_series(
        db, commodity=version.commodity_name, district=version.district,
        market=version.market_name, price_unit=version.price_unit, frequency=version.frequency)
    if (not series or not version.training_dataset_hash or series.dataset_hash != version.training_dataset_hash
            or version.frequency != "monthly" or series.observed_count < MIN_MONTHS
            or series.missing_ratio > MAX_GAP):
        raise ValueError("History is insufficient or changed since evaluation. Run training again.")
    if version.model_name in ("xgboost", "ensemble"):
        weather = load_weather_series_for_district(db, version.district)
        if _stored_weather_hash(version.training_parameters_json) != _weather_dataset_hash(weather):
            raise ValueError("Weather history changed since evaluation. Run training again.")
    return price_forecaster_service.promote_model_version(db, version_id)


def _stored_weather_hash(parameters):
    try:
        return json.loads(parameters or "{}").get("weather_dataset_hash")
    except (AttributeError, TypeError, ValueError):
        return None


def refresh_price_candidates(db, districts, *, horizons=range(1, 13), max_jobs=8):
    summary = dict(eligible_series=0, evaluated=0, unchanged=0, failed=0, deferred=0,
                   insufficient_history=0, passed=0, rejected=0, unavailable=0,
                   review_ids=[], recommended_review_ids=[])
    passing_ranked = []
    weather_hashes = {}
    jobs = []
    for scope in market_readiness(db, districts):
        if not scope["ready"]:
            summary["insufficient_history"] += 1
            continue
        district, commodity, unit = scope["district"], scope["commodity"], scope["unit"]
        series = load_market_series(db, commodity=commodity, district=district, price_unit=unit)
        if not series or series.observed_count < MIN_MONTHS or series.missing_ratio > MAX_GAP:
            summary["insufficient_history"] += 1
            continue
        summary["eligible_series"] += 1
        if district not in weather_hashes:
            weather_hashes[district] = _weather_dataset_hash(load_weather_series_for_district(db, district))
        newest = (db.query(func.max(Version.id))
                    .filter(Version.commodity_name == series.commodity_name, Version.district == series.district,
                            Version.market_name == "ALL", Version.price_unit == series.price_unit,
                            Version.frequency == "monthly")
                    .group_by(Version.horizon))
        versions = db.query(Version.horizon, Version.training_dataset_hash, Version.id,
                            Version.training_parameters_json).filter(Version.id.in_(newest)).all()
        latest = {h: (digest, idx, _stored_weather_hash(params)) for h, digest, idx, params in versions}
        for horizon in horizons:
            digest, idx, weather_digest = latest.get(horizon, (None, 0, None))
            if digest == series.dataset_hash and weather_digest == weather_hashes[district]:
                summary["unchanged"] += 1
            else:
                # Prefer series with no prior evaluation, then the oldest.
                jobs.append((idx, horizon, district, commodity, unit))
    summary["deferred"] = max(0, len(jobs) - max_jobs)
    for _, horizon, district, commodity, unit in sorted(jobs)[:max_jobs]:
        try:
            result = price_forecaster_service.evaluate_and_register_models(
                db, commodity=commodity, district=district, price_unit=unit, horizon=horizon,
                candidate_models=["naive", "seasonal_naive", "moving_average", "ets", "log_ets", "sarima", "xgboost", "ensemble"],
                include_flagged=False,
            )
            if result["status"] == "evaluated":
                summary["evaluated"] += 1
                job_passing = []
                for model in result["models_registered"]:
                    summary["passed" if model["passed_validation_gate"] else "rejected"] += 1
                    if model["passed_validation_gate"] and (model.get("backtest_folds") or 0) >= MIN_PROMOTION_FOLDS:
                        rmse_v = float(model["rmse"]) if model.get("rmse") is not None else float("inf")
                        mae_v = float(model["mae"]) if model.get("mae") is not None else float("inf")
                        entry = (rmse_v, mae_v, model["id"])
                        passing_ranked.append(entry)
                        job_passing.append(entry)
                if job_passing:
                    summary["recommended_review_ids"].append(min(job_passing)[2])
            elif result["status"] == "unavailable":
                summary["unavailable"] += 1
            else:
                summary["failed"] += 1
        except Exception:
            db.rollback()
            summary["failed"] += 1
            logger.exception("Backtest failed for %s / %s / %s / %s months", district, commodity, unit, horizon)
    summary["review_ids"] = [mid for _, _, mid in sorted(passing_ranked)]
    return summary
