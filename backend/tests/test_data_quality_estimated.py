"""Regression test ensuring /api/v1/data-quality/status reports ESTIMATED honestly."""

from datetime import date
from decimal import Decimal

from app.core.database import SessionLocal
from app.models.forecasting import PriceForecastHistory
from app.routers.data_quality import _dataset_summary


def test_dataset_summary_reports_estimated_instead_of_stale():
    db = SessionLocal()
    row = PriceForecastHistory(
        commodity_name="Banana",
        district="TestDqEstDist",
        market_name="ALL",
        price_unit="quintal",
        frequency="monthly",
        horizon=1,
        origin_date=date(2026, 12, 1),
        target_date=date(2027, 1, 1),
        expected_price=Decimal("4500.00"),
        data_quality="ESTIMATED",
        status="AVAILABLE",
    )
    db.add(row)
    db.commit()
    try:
        summary = _dataset_summary(
            db,
            PriceForecastHistory,
            "target_date",
            provenance_class="FORECAST_ESTIMATE",
        )
        assert summary["total_records"] >= 1
        assert summary["data_quality"] == "ESTIMATED"
        expected_estimated = db.query(PriceForecastHistory).filter(
            PriceForecastHistory.data_quality == "ESTIMATED"
        ).count()
        expected_live = db.query(PriceForecastHistory).filter(
            PriceForecastHistory.data_quality == "LIVE"
        ).count()
        assert summary["record_counts_by_quality"]["ESTIMATED"] == expected_estimated
        assert summary["live_records"] == expected_live
    finally:
        db.delete(row)
        db.commit()
        db.close()
