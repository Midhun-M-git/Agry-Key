"""M6.3 Tests: Causal Weather Windows, Strict Baseline Gate, and Yield Forecaster."""

from datetime import date, timedelta
import numpy as np
import pandas as pd
import pytest

from app.core.database import SessionLocal
from app.intelligence.evaluation.backtesting import walk_forward_backtest
from app.intelligence.forecasting.yield_forecaster import yield_forecaster
from app.intelligence.ingestion.production_ingestor import production_ingestor
from app.intelligence.processing.feature_builder import (
    HistoricalSeriesBundle,
    build_causal_features,
    load_weather_series_for_district,
)
from app.models.climate import WeatherObservation
from app.models.economics import DistrictCropProduction
from app.models.ingestion import DataQualityReport, IngestionRun


@pytest.fixture()
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.query(WeatherObservation).delete()
        db.query(DistrictCropProduction).delete()
        db.query(DataQualityReport).delete()
        db.query(IngestionRun).delete()
        db.commit()
        db.close()


def test_causal_weather_windows_exclude_forecast_and_future_data(db_session):
    base_d = date(2025, 1, 1)
    for i in range(100):
        d = base_d + timedelta(days=i)
        db_session.add(
            WeatherObservation(
                state="Kerala",
                district="Palakkad",
                latitude=10.78,
                longitude=76.65,
                observation_date=d,
                observation_type="HISTORICAL_DAILY",
                rainfall_mm=10.0 if i % 2 == 0 else 0.0,
                temp_mean_c=28.0,
                et0_evapotranspiration_mm=4.0,
                soil_moisture_0_to_7cm=0.25,
                dedupe_key=f"hist-{i}",
            )
        )
    # Add a FORECAST_DAILY row with extreme rainfall — must be excluded from historical loader!
    db_session.add(
        WeatherObservation(
            state="Kerala",
            district="Palakkad",
            latitude=10.78,
            longitude=76.65,
            observation_date=date(2025, 4, 12),
            observation_type="FORECAST_DAILY",
            rainfall_mm=9999.0,
            temp_mean_c=50.0,
            et0_evapotranspiration_mm=10.0,
            dedupe_key="fc-1",
        )
    )
    db_session.commit()

    w_df = load_weather_series_for_district(db_session, "Palakkad")
    assert len(w_df) == 100
    assert w_df["rainfall_mm"].max() == 10.0

    idx = pd.to_datetime(["2025-04-01", "2025-04-10"])
    series_df = pd.DataFrame(
        {"modal_price": [2500.0, 2550.0], "min_price": [2400.0, 2450.0], "max_price": [2600.0, 2650.0], "arrival_quantity": [np.nan, np.nan]},
        index=idx,
    )
    feat = build_causal_features(series_df, frequency="daily", horizon=7, weather_df=w_df)
    assert "weather_rain_sum_7d" in feat.columns
    assert "weather_rain_sum_90d" in feat.columns
    assert "weather_dry_spell_days_30d" in feat.columns
    assert "weather_rain_et0_balance_30d" in feat.columns
    assert feat.loc[pd.Timestamp("2025-04-01"), "weather_rain_sum_30d"] == pytest.approx(150.0)


def test_strict_validation_gate_rejects_non_improving_model():
    idx = pd.date_range("2024-01-01", periods=24, freq="MS")
    # Constant series: naive RMSE == 0.0, so any non-improving complex model must not beat baseline
    prices = [2800.0 for _ in range(24)]
    series_df = pd.DataFrame(
        {"modal_price": prices, "min_price": prices, "max_price": prices, "arrival_quantity": [np.nan] * 24},
        index=idx,
    )
    bundle = HistoricalSeriesBundle(
        commodity_name="Paddy (Dhan) Common",
        district="Palakkad",
        market_name="ALL",
        price_unit="quintal",
        frequency="monthly",
        series_df=series_df,
        observed_count=24,
        total_periods=24,
        missing_ratio=0.0,
        dataset_hash="const-hash",
        start_date=idx[0].date(),
        end_date=idx[-1].date(),
    )
    bt = walk_forward_backtest(bundle, horizon=1, candidate_models=["naive", "moving_average", "ets"])
    assert bt["status"] == "evaluated"
    assert bt["results"]["naive"]["passed_validation_gate"] is True
    # Strict gate: ETS cannot beat naive RMSE=0.0
    assert bt["results"]["ets"]["passed_validation_gate"] is False


def test_yield_forecaster_insufficient_data_and_evaluation(db_session):
    empty_res = yield_forecaster.evaluate_yield_models(db_session, "Paddy", "Palakkad")
    assert empty_res["status"] == "INSUFFICIENT_DATA"

    rows = []
    for yr in range(2015, 2025):
        for season, base_y in [("VIRIPPU", 3.1), ("MUNDAKAN", 3.4)]:
            rows.append({
                "state": "Kerala",
                "district": "Palakkad",
                "crop_name": "Paddy",
                "season": season,
                "agricultural_year": f"{yr}-{str(yr + 1)[-2:]}",
                "cultivated_area_ha": 35000.0 + (yr - 2015) * 100.0,
                "production_tonnes": (35000.0 + (yr - 2015) * 100.0) * (base_y + (yr - 2015) * 0.05),
                "official_source": "DES Kerala",
                "publication_date": f"{yr + 1}-12-01",
            })
    production_ingestor.ingest_records(db_session, rows)
    eval_res = yield_forecaster.evaluate_yield_models(db_session, "Paddy", "Palakkad")
    assert eval_res["status"] == "EVALUATED"
    assert eval_res["observation_count"] == 20
    assert "ridge" in eval_res["results"]
