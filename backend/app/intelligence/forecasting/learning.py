"""Re-evaluate changed district price series without publishing unreviewed models."""
import logging

from sqlalchemy import func

from app.intelligence.forecasting.price_forecaster import price_forecaster_service
from app.intelligence.processing.evidence import market_evidence
from app.intelligence.processing.feature_builder import load_market_series
from app.models.economics import MarketPriceTrend as M
from app.models.forecasting import ForecastModelVersion as Version

logger = logging.getLogger(__name__)


def refresh_price_candidates(db, districts, *, horizons=(1, 3, 4, 5, 6, 9, 12), max_jobs=8):
    scopes = (db.query(M.district, M.commodity_name, M.price_unit)
              .filter(M.district.in_(districts), *market_evidence())
              .group_by(M.district, M.commodity_name, M.price_unit)
              .having(func.count(func.distinct(M.observation_date)) >= 24)
              .order_by(M.district, M.commodity_name, M.price_unit).all())
    summary = dict(eligible_series=0, evaluated=0, unchanged=0, failed=0, deferred=0)
    jobs = []
    for district, commodity, unit in scopes:
        series = load_market_series(db, commodity=commodity, district=district, price_unit=unit)
        if not series or series.observed_count < 24 or series.missing_ratio > 0.2:
            continue
        summary["eligible_series"] += 1
        versions = (db.query(Version.horizon, Version.training_dataset_hash, Version.id)
                    .filter(Version.commodity_name == series.commodity_name, Version.district == series.district,
                            Version.market_name == "ALL", Version.price_unit == series.price_unit,
                            Version.frequency == "monthly")
                    .order_by(Version.id.asc()).all())
        latest = {h: (digest, idx) for h, digest, idx in versions}
        for horizon in horizons:
            digest, idx = latest.get(horizon, (None, 0))
            if digest == series.dataset_hash:
                summary["unchanged"] += 1
            else:
                # Prefer series with no prior evaluation, then the oldest.
                jobs.append((idx, horizon, district, commodity, unit))
    summary["deferred"] = max(0, len(jobs) - max_jobs)
    for _, horizon, district, commodity, unit in sorted(jobs)[:max_jobs]:
        try:
            result = price_forecaster_service.evaluate_and_register_models(
                db, commodity=commodity, district=district, price_unit=unit, horizon=horizon,
                candidate_models=["naive", "seasonal_naive", "moving_average", "ets", "xgboost"],
                include_flagged=False,
            )
            if result["status"] == "evaluated":
                summary["evaluated"] += 1
            else:
                summary["failed"] += 1
        except Exception:
            db.rollback()
            summary["failed"] += 1
            logger.exception("Backtest failed for %s / %s / %s / %s months", district, commodity, unit, horizon)
    return summary
