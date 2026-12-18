from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.intelligence.forecasting.learning import (
    publish_reviewed_price_model, refresh_price_candidates, training_report,
)
from app.intelligence.ingestion import scheduler
from app.models.economics import MarketPriceTrend
from app.models.climate import WeatherObservation
from app.models.forecasting import ForecastModelVersion


@pytest.fixture
def database():
    engine = create_engine("sqlite://")
    MarketPriceTrend.__table__.create(engine)
    WeatherObservation.__table__.create(engine)
    ForecastModelVersion.__table__.create(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def test_historical_weather_excludes_forecasts_duplicates_and_other_regions(database, monkeypatch):
    from datetime import timedelta
    from app.services.agricultural_data_service import agricultural_data_service

    today = date(2026, 10, 1)
    monkeypatch.setattr("app.services.agricultural_data_service.today_ist", lambda: today)
    for offset, kind, state, rain in [
        (1, "HISTORICAL_DAILY", "Kerala", 1),
        *[(i, "HISTORICAL_DAILY", "Kerala", 2) for i in range(1, 31)],
        (-1, "HISTORICAL_DAILY", "Kerala", 100),
        (2, "FORECAST_DAILY", "Kerala", 100),
        (3, "HISTORICAL_DAILY", "Tamil Nadu", 100),
    ]:
        database.add(WeatherObservation(
            district="Palakkad", state=state, observation_date=today - timedelta(days=offset),
            dedupe_key=f"{offset}-{kind}-{state}-{rain}",
            observation_type=kind, latitude=10.7, longitude=76.6, rainfall_mm=rain, temp_mean_c=rain,
        ))
    database.commit()
    ctx = agricultural_data_service.resolve_environmental_context(db=database, use_regional_soil_estimate=False)
    assert ctx["rainfall_mm"] == 60
    assert ctx["temperature_c"] == 2
    from app.services.location_intelligence_service import resolve_weather_for_location
    monkeypatch.setattr("app.services.location_intelligence_service.today_ist", lambda: today)
    cached = resolve_weather_for_location(database, state="Kerala", district="Palakkad",
                                          latitude=10.7, longitude=76.6)
    assert cached["rainfall_mm"] == 60 and cached["observation_count"] == 30


def quote(month, day=1, unit="quintal", source="AGMARKNET Historical Export"):
    return MarketPriceTrend(
        state="Kerala", district="Thrissur", mandi_name="Market", sector="CROP",
        commodity_name="Banana", price_unit=unit, official_source=source,
        observation_date=date(2020 + month // 12, month % 12 + 1, day),
        modal_price=100 + month, min_price=90 + month, max_price=110 + month,
        validation_status="VALID",
    )


def test_market_alert_tracks_current_feed_per_district(database, monkeypatch):
    from datetime import datetime, timezone
    from app.intelligence.processing.evidence import today_ist

    worker = scheduler.DataIngestionScheduler()
    monkeypatch.setattr(worker, "_priority_districts", lambda: ["Thrissur", "Palakkad"])
    old, live = quote(1), quote(2)
    old.data_quality = "STALE"
    live.is_live, live.data_quality = True, "LIVE"
    live.observation_date = today_ist()
    live.fetched_at = datetime.now(timezone.utc)
    database.add_all([old, live])
    database.commit()
    assert worker.districts_missing_prices(database) == ["Palakkad"]
    live.observation_date = old.observation_date
    database.commit()
    assert worker.districts_missing_prices(database) == ["Palakkad", "Thrissur"]


def test_training_needs_distinct_months_and_homogeneous_evidence(database):
    database.add_all([quote(0, d) for d in range(1, 26)])
    database.add_all([quote(m) for m in range(1, 23)])
    database.add_all([quote(23, source="synthetic"), quote(23, unit="kg")])
    database.flush()
    report = training_report(database, ["Thrissur", "Ernakulam"])["districts"]
    assert report["Thrissur"]["longest_observed_months"] == 23
    assert report["Thrissur"]["ready_series"] == 0
    assert report["Ernakulam"]["series"] == 0
    database.add(quote(23))
    database.flush()
    assert training_report(database, ["Thrissur"])["districts"]["Thrissur"]["ready_series"] == 1


def test_training_persists_versions_and_skips_unchanged_series(database):
    # 30 months (not 24): with identical-window scoring (H1), the common
    # origins for all candidates on 24 months yield only ~5 folds, below
    # the 6-fold promotion floor (H5) exercised at the end of this test.
    database.add_all([quote(m) for m in range(30)])
    database.commit()
    first = refresh_price_candidates(database, ["Thrissur"], horizons=(1, 2), max_jobs=1)
    assert first["evaluated"] == first["deferred"] == 1
    assert first["failed"] == 0
    versions = database.query(ForecastModelVersion).all()
    assert versions and all(v.deployment_status in {"VALIDATED", "REJECTED"} for v in versions)
    second = refresh_price_candidates(database, ["Thrissur"], horizons=(1,))
    assert second["unchanged"] == 1 and second["evaluated"] == 0
    database.add(WeatherObservation(
        district="Thrissur", state="Kerala", observation_date=date(2021, 1, 7),
        latitude=10.5, longitude=76.2, rainfall_mm=6, dedupe_key="weather-change"))
    database.flush()
    changed = refresh_price_candidates(database, ["Thrissur"], horizons=(1,), max_jobs=0)
    assert changed["unchanged"] == 0 and changed["deferred"] == 1
    database.rollback()
    candidate = versions[0]
    candidate.passed_validation_gate = False
    with pytest.raises(ValueError, match="backtest"):
        publish_reviewed_price_model(database, candidate.id)
    candidate.passed_validation_gate = True
    candidate.deployment_status = "VALIDATED"
    database.add(quote(30))
    database.flush()
    with pytest.raises(ValueError, match="changed"):
        publish_reviewed_price_model(database, candidate.id)
    database.rollback()
    candidate.passed_validation_gate = True
    candidate.deployment_status = "VALIDATED"
    assert publish_reviewed_price_model(database, candidate.id).deployment_status == "PROMOTED"


def test_worker_reports_partial_run_and_releases_lock(database, monkeypatch):
    worker = scheduler.DataIngestionScheduler()
    monkeypatch.setattr(worker, "_priority_districts", lambda: ["Thrissur", "Ernakulam"])
    monkeypatch.setattr(worker, "run_history_job", lambda: {"status": "SKIPPED"})
    monkeypatch.setattr(worker, "run_learning_job", lambda: {"failed": 0})
    monkeypatch.setattr(worker, "_matured", lambda: {"new_actuals": 0})
    monkeypatch.setattr(scheduler, "SessionLocal", lambda: Session(database.get_bind()))

    resumes = []

    def ingest(db, district, resume):
        resumes.append(resume)
        if district == "Thrissur":
            raise TimeoutError("private provider details")
        return SimpleNamespace(status="SUCCESS", records_inserted=1)

    monkeypatch.setattr(scheduler.market_ingestor, "ingest_paginated_from_data_gov", ingest)
    result = worker.run_training_cycle()
    assert resumes == [True, True]
    assert result["status"] == "PARTIAL" and result["market"][1]["inserted"] == 1
    assert "private provider details" not in str(result)
    assert not worker._lock.locked()


def test_case_insensitive_district_readiness_and_missing_history_csv(database, monkeypatch, tmp_path):
    database.add(quote(0))
    database.flush()
    report = training_report(database, ["thrissur", "Ernakulam"])
    assert report["districts"]["thrissur"]["longest_observed_months"] == 1
    assert report["districts"]["Ernakulam"]["series"] == 0

    worker = scheduler.DataIngestionScheduler()
    missing_csv = str(tmp_path / "does_not_exist_agmarknet.csv")
    monkeypatch.setattr(scheduler.settings, "MARKET_HISTORY_CSV_PATH", missing_csv)
    hist_res = worker.run_history_job()
    assert hist_res["status"] == "SKIPPED" and hist_res["reason"]
    assert missing_csv not in str(hist_res)


def test_historical_csv_ingestion_preserves_historical_quality(database, tmp_path):
    from app.intelligence.ingestion.market_ingestor import market_ingestor
    from app.models.economics import MarketPriceRawRecord
    from app.models.ingestion import DataQualityReport, IngestionRun

    DataQualityReport.__table__.create(database.get_bind(), checkfirst=True)
    IngestionRun.__table__.create(database.get_bind(), checkfirst=True)
    MarketPriceRawRecord.__table__.create(database.get_bind(), checkfirst=True)

    csv_file = tmp_path / "agmarknet_export.csv"
    csv_file.write_text(
        "state,district,market,commodity,arrival_date,modal_price,min_price,max_price,price_unit,official_source\n"
        "Kerala,Palakkad,Palakkad APMC,Banana,2024-01-15,3800,3500,4100,quintal,   \n",
        encoding="utf-8",
    )
    run = market_ingestor.ingest_historical_csv(database, str(csv_file))
    assert run.status == "SUCCESS"
    assert run.records_inserted == 1
    row = database.query(MarketPriceTrend).one()
    assert row.data_quality == "HISTORICAL"
    assert row.is_live is False
    assert row.official_source == "AGMARKNET Historical Export"


def test_cli_exit_codes_for_readiness_learn_daily_and_publish(database, monkeypatch, capsys):
    import json
    import sys
    from scripts import run_daily_ingestion

    # 30 months so the publish flow clears the 6-fold promotion floor (H5)
    # on identical evaluation windows (H1).
    database.add_all([quote(m) for m in range(30)])
    database.commit()
    engine = database.get_bind()
    monkeypatch.setattr(run_daily_ingestion, "SessionLocal", lambda: Session(engine))

    # readiness exits 0 and writes JSON without changing DB rows
    monkeypatch.setattr(sys, "argv", ["run_daily_ingestion.py", "--mode", "readiness", "--districts", "Thrissur"])
    assert run_daily_ingestion.main() == 0
    readiness_out = json.loads(capsys.readouterr().out)
    assert readiness_out["districts"]["Thrissur"]["ready_series"] == 1

    # learn exits 1 on PARTIAL, 0 on COMPLETED
    monkeypatch.setattr(run_daily_ingestion.ingestion_scheduler, "run_training_cycle", lambda: {"status": "PARTIAL"})
    monkeypatch.setattr(sys, "argv", ["run_daily_ingestion.py", "--mode", "learn"])
    assert run_daily_ingestion.main() == 1
    capsys.readouterr()

    monkeypatch.setattr(run_daily_ingestion.ingestion_scheduler, "run_training_cycle", lambda: {"status": "COMPLETED"})
    assert run_daily_ingestion.main() == 0
    capsys.readouterr()

    # daily exits 1 when a step fails, 0 when skipped/success
    monkeypatch.setattr(
        run_daily_ingestion.ingestion_scheduler,
        "run_full_cycle",
        lambda **_: {"status": "COMPLETED", "fuel": {"status": "FAILED"}},
    )
    monkeypatch.setattr(sys, "argv", ["run_daily_ingestion.py", "--mode", "daily"])
    assert run_daily_ingestion.main() == 1
    capsys.readouterr()

    monkeypatch.setattr(
        run_daily_ingestion.ingestion_scheduler,
        "run_full_cycle",
        lambda **_: {"status": "COMPLETED", "fuel": {"status": "SKIPPED"}},
    )
    assert run_daily_ingestion.main() == 0
    capsys.readouterr()

    # publish rejects invalid candidate with nonzero exit 1 and promotes valid candidate with exit 0
    refresh_price_candidates(database, ["Thrissur"], horizons=(1,), max_jobs=1)
    candidate = database.query(ForecastModelVersion).first()
    assert candidate is not None
    candidate.passed_validation_gate = False
    database.commit()

    monkeypatch.setattr(
        sys, "argv", ["run_daily_ingestion.py", "--mode", "publish", "--reviewed-version", str(candidate.id)]
    )
    assert run_daily_ingestion.main() == 1
    capsys.readouterr()

    candidate.passed_validation_gate = True
    candidate.deployment_status = "VALIDATED"
    database.commit()
    assert run_daily_ingestion.main() == 0
    pub_out = json.loads(capsys.readouterr().out)
    assert pub_out["status"] == "PROMOTED"


def test_review_ids_and_validated_selection_prioritize_lowest_rmse(database, monkeypatch):
    monkeypatch.setattr("app.intelligence.forecasting.price_forecaster.today_ist", lambda: date(2023, 12, 31))
    from app.intelligence.forecasting.price_forecaster import price_forecaster_service

    # Seasonal + upward trend over 36 months so seasonal/ML models differ in RMSE from naive
    database.add_all(
        [
            MarketPriceTrend(
                state="Kerala",
                district="Palakkad",
                mandi_name="Market",
                sector="CROP",
                commodity_name="Banana",
                price_unit="quintal",
                official_source="AGMARKNET Historical Export",
                observation_date=date(2021 + m // 12, m % 12 + 1, 1),
                modal_price=3000 + 25 * m + (400 if (m % 12) in (3, 4, 8, 9) else -200),
                min_price=2800 + 25 * m,
                max_price=3500 + 25 * m,
                validation_status="VALID",
            )
            for m in range(36)
        ]
    )
    database.commit()

    res = refresh_price_candidates(database, ["Palakkad"], horizons=(1,), max_jobs=1)
    assert res["evaluated"] == 1
    assert res["passed"] >= 1
    assert res["recommended_review_ids"]
    assert res["review_ids"][0] == res["recommended_review_ids"][0]

    rmses = [
        float(database.get(ForecastModelVersion, vid).rmse)
        for vid in res["review_ids"]
    ]
    assert rmses == sorted(rmses)

    best_id = res["recommended_review_ids"][0]
    best_model = database.get(ForecastModelVersion, best_id)
    fc = price_forecaster_service.forecast_harvest_price(
        database,
        commodity="Banana",
        district="Palakkad",
        frequency="monthly",
        horizon=1,
        allow_validated_candidate=True,
        persist_history=False,
    )
    assert fc["status"] == "available"
    assert fc["model_version"] == best_model.model_version
    monkeypatch.setattr("app.intelligence.forecasting.price_forecaster.today_ist", lambda: date(2025, 2, 1))
    stale = price_forecaster_service.forecast_harvest_price(
        database, commodity="Banana", district="Palakkad", frequency="monthly",
        horizon=1, allow_validated_candidate=True, persist_history=False,
    )
    assert stale["status"] == "unavailable"


def test_combined_agmarknet_csv_skips_season_reports_and_normalizes_keralam_aliases(database, tmp_path, monkeypatch):
    import json
    import sys
    from app.intelligence.ingestion.market_ingestor import market_ingestor
    from app.models.economics import MarketPriceRawRecord
    from app.models.ingestion import DataQualityReport, IngestionRun
    from scripts import run_daily_ingestion

    DataQualityReport.__table__.create(database.get_bind(), checkfirst=True)
    IngestionRun.__table__.create(database.get_bind(), checkfirst=True)
    MarketPriceRawRecord.__table__.create(database.get_bind(), checkfirst=True)

    csv_file = tmp_path / "combined_crop_data.csv"
    csv_file.write_text(
        "Record_Type,Report_Year,Commodity_Group,Commodity,MSP_Rs_per_Quintal,Kharif_Price_Rs_per_Quintal,"
        "Kharif_Arrival_MT,Rabi_Price_Rs_per_Quintal,Rabi_Arrival_MT,State,District,Market,Variety,Grade,"
        "Arrival_Date,Min_Price,Max_Price,Modal_Price\n"
        "Season Report,2026-27,Cereals,Paddy(Common),2441,2900.35,11527548.49,,,,,,,,,,,\n"
        "Daily Mandi Price,,,Cluster beans,,,,,,Keralam,Palakad,Palakkad Market,Local,FAQ,15/12/2026,4000,4500,4200\n"
        "Daily Mandi Price,,,Banana,,,,,,Keralam,Thirssur,Thrissur APMC,Nendran,FAQ,15/12/2026,5000,5600,5300\n",
        encoding="utf-8",
    )

    run = market_ingestor.ingest_historical_csv(database, str(csv_file))
    assert run.status == "SUCCESS"
    assert run.records_inserted == 2
    assert run.records_rejected == 0
    assert json.loads(run.details_json)["skipped_summary_rows"] == 1

    rows = database.query(MarketPriceTrend).order_by(MarketPriceTrend.district).all()
    assert [(r.state, r.district, r.commodity_name, r.observation_date.isoformat(), r.data_quality, r.is_live) for r in rows] == [
        ("Kerala", "Palakkad", "Cluster beans", "2026-12-15", "HISTORICAL", False),
        ("Kerala", "Thrissur", "Banana", "2026-12-15", "HISTORICAL", False),
    ]

    monkeypatch.setattr(
        sys,
        "argv",
        ["run_daily_ingestion.py", "--mode", "daily", "--dry-run", "--market-csv", str(csv_file)],
    )
    assert run_daily_ingestion.main() == 0
    assert run_daily_ingestion.settings.MARKET_HISTORY_CSV_PATH == str(csv_file)
