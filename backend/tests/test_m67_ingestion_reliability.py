"""Focused M6.7 regression tests for ingestion checkpoints, freshness, and reporting."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import call, patch

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality
from app.intelligence.ingestion import scheduler as scheduler_module
from app.intelligence.ingestion.base_ingestor import retry_with_backoff
from app.intelligence.ingestion.market_ingestor import MarketIngestor
from app.intelligence.ingestion.scheduler import DataIngestionScheduler
from app.intelligence.ingestion.weather_ingestor import WeatherIngestor
from app.models.climate import WeatherObservation
from app.models.economics import MarketPriceRawRecord, MarketPriceTrend
from app.models.ingestion import DataQualityReport, IngestionRun


def _sqlite_engine(*models):
    engine = create_engine("sqlite://")
    for model in models:
        model.__table__.create(engine)
    return engine


def test_market_ingestion_preserves_missing_arrivals_as_null():
    """Missing official arrival data remains NULL through validation and database storage."""
    engine = _sqlite_engine(MarketPriceTrend, MarketPriceRawRecord, IngestionRun, DataQualityReport)
    observation_date = date(2024, 2, 10)
    record = {
        "commodity_name": "Paddy",
        "sector": "CROP",
        "state": "Kerala",
        "district": "Palakkad",
        "mandi_name": "Palakkad Test Mandi",
        "arrival_date": observation_date,
        "observation_date": observation_date,
        "modal_price": 2800,
        "min_price": 2700,
        "max_price": 2900,
        "price_unit": "quintal",
        "official_source": "AGMARKNET test fixture",
        "source_id": "data_gov_in:test-arrival-null",
        "fetched_at": datetime.now(timezone.utc),
        "data_quality": DataQuality.HISTORICAL.value,
        "is_live": False,
        # Deliberately omit arrival_quantity: absent is not equivalent to zero.
        "raw_record": {"commodity": "Paddy", "arrival_date": observation_date.isoformat()},
    }

    try:
        with Session(engine) as db:
            run = MarketIngestor().ingest_records(
                db,
                [record],
                job_name="m67_missing_arrival_null_test",
                resource_id="test-arrival-null",
            )
            stored = db.query(MarketPriceTrend).one()
            assert run.records_inserted == 1
            assert stored.arrival_quantity is None
    finally:
        engine.dispose()


def test_weather_backfill_chunks_history_and_keeps_forecasts_estimated(monkeypatch):
    """Chunked archive rows remain historical; forecast rows and missing rainfall remain distinct."""
    engine = _sqlite_engine(WeatherObservation, IngestionRun, DataQualityReport)
    ingestor = WeatherIngestor(max_retries=1)
    calls = []
    start = date(2024, 1, 1)
    end = date(2024, 1, 4)

    def fake_archive_fetch(*, latitude, longitude, district, state, start_date, end_date, spatial_precision):
        calls.append((start_date, end_date))
        rows = []
        current = start_date
        while current <= end_date:
            rows.append({
                "state": state,
                "district": district,
                "latitude": latitude,
                "longitude": longitude,
                "spatial_precision": spatial_precision,
                "observation_date": current.isoformat(),
                "observation_type": "HISTORICAL_DAILY",
                "rainfall_mm": None,
                "temp_min_c": 20.0,
                "temp_mean_c": 25.0,
                "temp_max_c": 30.0,
                "source_name": "Open-Meteo Historical Archive",
                "data_quality": DataQuality.HISTORICAL.value,
                "fetched_at": datetime.now(timezone.utc),
            })
            current += timedelta(days=1)
        return rows

    monkeypatch.setattr(ingestor, "fetch_historical_weather", fake_archive_fetch)
    forecast_date = (date.today() + timedelta(days=1)).isoformat()
    monkeypatch.setattr(
        ingestor,
        "_http_get_with_retry",
        lambda _url, _params: {
            "daily": {
                "time": [forecast_date],
                "precipitation_sum": [None],
                "temperature_2m_max": [31.0],
                "temperature_2m_min": [21.0],
                "temperature_2m_mean": [26.0],
                "relative_humidity_2m_mean": [75.0],
                "et0_fao_evapotranspiration": [3.2],
            }
        },
    )

    try:
        with Session(engine) as db:
            runs = ingestor.backfill_district_history(
                db,
                district="Palakkad",
                start_date=start,
                end_date=end,
                chunk_days=2,
            )
            forecast_run = ingestor.ingest_forecast_for_district(db, district="Palakkad", forecast_days=1)

            assert calls == [(date(2024, 1, 1), date(2024, 1, 2)), (date(2024, 1, 3), date(2024, 1, 4))]
            assert [run.records_inserted for run in runs] == [2, 2]
            assert forecast_run.records_inserted == 1

            historical_rows = (
                db.query(WeatherObservation)
                .filter(WeatherObservation.observation_type == "HISTORICAL_DAILY")
                .order_by(WeatherObservation.observation_date)
                .all()
            )
            assert len(historical_rows) == 4
            assert all(row.data_quality == DataQuality.HISTORICAL.value for row in historical_rows)
            assert all(row.rainfall_mm is None for row in historical_rows)

            forecast_row = (
                db.query(WeatherObservation)
                .filter(WeatherObservation.observation_type == "FORECAST_DAILY")
                .one()
            )
            assert forecast_row.data_quality == DataQuality.ESTIMATED.value
            assert forecast_row.rainfall_mm is None
    finally:
        engine.dispose()


def test_full_cycle_reports_partial_when_nested_step_fails(monkeypatch):
    scheduler = DataIngestionScheduler()
    defaults = {
        "run_history_job": {"status": "SKIPPED"},
        "run_market_job": [{"district": "Palakkad", "status": "FAILED"}],
        "run_weather_job": [{"district": "Palakkad", "status": "SUCCESS"}],
        "run_forecast_weather_job": [],
        "run_soil_spatial_job": [],
        "run_fuel_job": {"status": "SKIPPED"},
        "run_production_job": {"status": "SKIPPED"},
        "run_cost_job": {"status": "SUCCESS"},
        "run_data_processing_job": {"status": "SUCCESS"},
        "run_learning_job": {"failed": 1},
        "_matured": {"status": "SUCCESS"},
        "check_freshness_and_drift": {"status": "SUCCESS"},
    }
    for name, result in defaults.items():
        if name in {"run_fuel_job", "run_production_job", "run_cost_job"}:
            monkeypatch.setattr(scheduler, name, lambda csv_path=None, result=result: result)
        else:
            monkeypatch.setattr(scheduler, name, lambda result=result: result)

    summary = scheduler.run_full_cycle()
    assert summary["status"] == "PARTIAL"
    assert summary["failed_steps"] == ["market", "learning"]


def test_full_cycle_treats_optional_skips_as_non_failures(monkeypatch):
    scheduler = DataIngestionScheduler()
    results = {
        "run_history_job": {"status": "SKIPPED"},
        "run_market_job": [{"district": "Palakkad", "status": "SUCCESS"}],
        "run_weather_job": [],
        "run_forecast_weather_job": [],
        "run_soil_spatial_job": [],
        "run_fuel_job": {"status": "SKIPPED"},
        "run_production_job": {"status": "SKIPPED"},
        "run_cost_job": {"status": "SKIPPED"},
        "run_data_processing_job": {"status": "SUCCESS"},
        "run_learning_job": {"failed": 0},
        "_matured": {"status": "SUCCESS"},
        "check_freshness_and_drift": {"status": "SUCCESS"},
    }
    for name, result in results.items():
        if name in {"run_fuel_job", "run_production_job", "run_cost_job"}:
            monkeypatch.setattr(scheduler, name, lambda csv_path=None, result=result: result)
        else:
            monkeypatch.setattr(scheduler, name, lambda result=result: result)

    summary = scheduler.run_full_cycle()
    assert summary["status"] == "COMPLETED"
    assert summary["failed_steps"] == []
    assert summary["alerts"] == []

    from app.core.config import settings
    monkeypatch.setattr(settings, "MARKET_STALE_ALERT_COUNT", 3)
    monkeypatch.setattr(scheduler, "check_freshness_and_drift",
                        lambda: {"stale_market_records": 3, "drift_alert": True})
    assert scheduler.run_full_cycle()["alerts"] == ["forecast_drift", "stale_market"]


def test_full_cycle_skips_when_another_cycle_owns_the_lock():
    scheduler = DataIngestionScheduler()
    assert scheduler._lock.acquire(blocking=False)
    try:
        summary = scheduler.run_full_cycle()
    finally:
        scheduler._lock.release()

    assert summary["status"] == "SKIPPED"
    assert summary["reason"] == "Ingestion cycle already running"


def test_scheduled_market_job_resumes_checkpoints(monkeypatch):
    scheduler = DataIngestionScheduler()
    db = type("FakeSession", (), {"close": lambda self: setattr(self, "closed", True)})()
    db.closed = False
    calls = []
    monkeypatch.setattr(scheduler, "_priority_districts", lambda: ["Palakkad", "Thrissur"])
    monkeypatch.setattr(scheduler_module, "SessionLocal", lambda: db)

    def ingest(_db, district, resume):
        calls.append((district, resume))
        return SimpleNamespace(status="SUCCESS", records_inserted=1)

    monkeypatch.setattr(scheduler_module.market_ingestor, "ingest_paginated_from_data_gov", ingest)
    result = scheduler.run_market_job()

    assert calls == [("Palakkad", True), ("Thrissur", True)]
    assert [item["inserted"] for item in result] == [1, 1]
    assert db.closed is True


def test_scheduler_stale_transition_uses_configured_age_and_preserves_fresh_rows(monkeypatch):
    engine = _sqlite_engine(MarketPriceTrend, IngestionRun, DataQualityReport)
    now = datetime.now(timezone.utc)

    def market_row(key, fetched_at):
        return MarketPriceTrend(
            commodity_name="Paddy",
            sector="CROP",
            state="Kerala",
            district="Palakkad",
            mandi_name="Palakkad APMC",
            observation_date=date.today(),
            modal_price=Decimal("2800"),
            min_price=Decimal("2700"),
            max_price=Decimal("2900"),
            official_source="scheduler stale transition test",
            data_quality=DataQuality.LIVE.value,
            validation_status="VALID",
            is_live=True,
            dedupe_key=key,
            fetched_at=fetched_at,
        )

    try:
        with Session(engine) as db:
            db.add_all([
                market_row("stale-transition-old", now - timedelta(hours=72)),
                market_row("stale-transition-fresh", now - timedelta(hours=1)),
            ])
            db.commit()

        monkeypatch.setattr(scheduler_module.settings, "MARKET_STALE_HOURS", 48)
        monkeypatch.setattr(scheduler_module, "SessionLocal", lambda: Session(engine))
        result = DataIngestionScheduler().run_data_processing_job()

        assert result == {"status": "SUCCESS", "transitioned_to_stale": 1}
        with Session(engine) as db:
            old = db.query(MarketPriceTrend).filter_by(dedupe_key="stale-transition-old").one()
            fresh = db.query(MarketPriceTrend).filter_by(dedupe_key="stale-transition-fresh").one()
            assert old.data_quality == DataQuality.STALE.value
            assert old.is_live is False
            assert fresh.data_quality == DataQuality.LIVE.value
            assert fresh.is_live is True
            assert db.query(IngestionRun).filter_by(job_name="data_processing", status="SUCCESS").count() == 1
    finally:
        engine.dispose()


def test_retry_with_backoff_caps_delay_and_attempt_count():
    attempts = 0

    def always_fails():
        nonlocal attempts
        attempts += 1
        raise TimeoutError("temporary source failure")

    with patch("app.intelligence.ingestion.base_ingestor.time.sleep") as sleep_mock:
        try:
            retry_with_backoff(
                always_fails,
                max_retries=4,
                base_delay=0.5,
                max_delay=1.0,
                retryable_exceptions=(TimeoutError,),
            )
        except TimeoutError as exc:
            assert str(exc) == "temporary source failure"
        else:
            raise AssertionError("Expected the final retry to re-raise the source failure")

    assert attempts == 4
    assert sleep_mock.call_args_list == [call(0.5), call(1.0), call(1.0)]
