"""Comprehensive tests for Phase 2 Market Price Forecasting, Leakage, Metrics, and Model Versioning."""

from datetime import date, datetime, timedelta, timezone
import math
import uuid

from fastapi.testclient import TestClient
import pandas as pd
import pytest

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.evaluation.backtesting import walk_forward_backtest
from app.intelligence.evaluation.model_metrics import compute_forecast_metrics
from app.intelligence.forecasting.price_forecaster import price_forecaster_service
from app.intelligence.ingestion.market_ingestor import MarketIngestor
from app.intelligence.processing.feature_builder import build_causal_features, load_market_series
from app.main import app
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory
from app.services.dl_forecasting_client import dl_forecasting_client


client = TestClient(app)


def _seed_test_monthly_series(
    db,
    commodity: str,
    district: str,
    mandi: str,
    months: int = 30,
    base_price: float = 2800.0,
    skip_indices: set[int] | None = None,
) -> None:
    """Test-only fixture inserting deterministic seasonal + trend monthly observations."""
    start = date(2024, 1, 1)
    records = []
    for i in range(months):
        if skip_indices and i in skip_indices:
            continue
        obs_d = (pd.Timestamp(start) + pd.DateOffset(months=i)).date()
        seasonal = 220.0 * math.sin(2.0 * math.pi * obs_d.month / 12.0)
        trend = 12.0 * i
        modal = round(base_price + seasonal + trend, 2)
        records.append({
            "commodity_name": commodity,
            "district": district,
            "state": "Kerala",
            "mandi_name": mandi,
            "modal_price": modal,
            "min_price": round(modal - 150.0, 2),
            "max_price": round(modal + 150.0, 2),
            "price_unit": "quintal",
            "arrival_quantity": 100.0 + (i % 5) * 10.0,
            "observation_date": obs_d.isoformat(),
            "official_source": f"Fixture Source {mandi}",
            "fetched_at": datetime.now(timezone.utc),
            "is_live": False,
            "data_quality": DataQuality.HISTORICAL.value,
        })
    ingestor = MarketIngestor()
    run = ingestor.ingest_records(db, records, job_name="phase2_test_fixture")
    assert run.records_inserted == len(records)


def test_metrics_handle_zero_and_near_zero_actuals_safely():
    """Verify MAPE is guarded against zero/near-zero actuals while MAE, RMSE, sMAPE remain finite."""
    actuals = [0.0, 0.2, 0.0]
    preds = [1.0, 0.5, 0.0]
    m = compute_forecast_metrics(actuals, preds)

    assert m["mape"] is None  # All actuals < epsilon (1.0), must not divide by zero or return inf
    assert m["mae"] is not None and math.isfinite(m["mae"])
    assert m["rmse"] is not None and math.isfinite(m["rmse"])
    assert m["smape"] is not None and math.isfinite(m["smape"])


def test_no_future_data_leakage_in_features_and_training_slices():
    """Mutating future prices after cutoff T must NOT change features, training rows, or predictions at T."""
    dates = pd.date_range("2024-01-01", periods=20, freq="MS")
    prices_a = [2500.0 + 50.0 * i for i in range(20)]
    prices_b = prices_a[:12] + [99999.0] * 8  # Wildly mutate all observations after cutoff index 11

    df_a = pd.DataFrame({"modal_price": prices_a, "min_price": prices_a, "max_price": prices_a, "arrival_quantity": [100.0] * 20}, index=dates)
    df_b = pd.DataFrame({"modal_price": prices_b, "min_price": prices_b, "max_price": prices_b, "arrival_quantity": [100.0] * 20}, index=dates)

    # Also test weather causality: weather after the origin period's
    # availability date (2024-12-31 for the Dec-2024 monthly origin) must NOT
    # leak into that origin. Weather *within* Dec 2024 is legitimately known
    # at availability (H3 availability semantics).
    w_dates = pd.date_range("2024-01-01", "2025-08-01", freq="D")
    weather_a = pd.DataFrame({
        "observation_date": w_dates,
        "rainfall_mm": [5.0] * len(w_dates),
        "temp_mean_c": [28.0] * len(w_dates),
        "et0_evapotranspiration_mm": [4.0] * len(w_dates),
    })
    weather_b = weather_a.copy()
    weather_b.loc[weather_b["observation_date"] > pd.Timestamp("2024-12-31"), "rainfall_mm"] = 999.0

    feat_a = build_causal_features(df_a, frequency="monthly", horizon=3, weather_df=weather_a)
    feat_b = build_causal_features(df_b, frequency="monthly", horizon=3, weather_df=weather_b)

    cutoff_idx = 11  # 2024-12-01
    cutoff_date = feat_a.iloc[cutoff_idx]["origin_date"]

    # Feature columns at cutoff origin must be bit-for-bit identical
    feature_cols = [c for c in feat_a.columns if c not in ("target_price",)]
    pd.testing.assert_series_equal(feat_a.iloc[cutoff_idx][feature_cols], feat_b.iloc[cutoff_idx][feature_cols])

    # Supervised training slice filtered by target_date <= cutoff_date must also have identical target_price!
    train_a = feat_a[feat_a["target_date"] <= cutoff_date].dropna(subset=["target_price"])
    train_b = feat_b[feat_b["target_date"] <= cutoff_date].dropna(subset=["target_price"])
    pd.testing.assert_frame_equal(train_a, train_b)


def test_missing_periods_preserved_as_nan_and_insufficient_history_unavailable():
    """Calendar gaps stay NaN (not invented), and short series return unavailable."""
    uid = uuid.uuid4().hex[:6]
    mandi = f"GapMandi-{uid}"
    crop = f"CardamomGap-{uid}"

    db = SessionLocal()
    try:
        # Insert only 4 non-contiguous months (months 0, 2, 4, 5)
        _seed_test_monthly_series(db, crop, "Palakkad", mandi, months=6, skip_indices={1, 3})
        bundle = load_market_series(db, commodity=crop, district="Palakkad", market=mandi, frequency="monthly")
        assert bundle is not None
        assert bundle.observed_count == 4
        assert bundle.total_periods == 6
        assert bundle.missing_ratio == round(2 / 6, 4)
        # Verify gap slots are strictly NaN
        assert int(bundle.series_df["modal_price"].isna().sum()) == 2

        # Insufficient history (< 6 observed months) must return unavailable
        eval_res = price_forecaster_service.evaluate_and_register_models(
            db, commodity=crop, district="Palakkad", market=mandi, frequency="monthly", horizon=2
        )
        assert eval_res["status"] == "unavailable"
        assert eval_res["models_registered"] == []
    finally:
        db.close()


def test_walk_forward_backtest_compares_baselines_ets_sarima_xgboost_and_versions(monkeypatch):
    """
    Runs chronological walk-forward validation across naive, seasonal_naive, moving_average,
    ets, sarima, and xgboost; verifies version storage, non-auto-promotion, and explicit promotion.
    """
    uid = uuid.uuid4().hex[:6]
    mandi = f"PalakkadMandi-{uid}"
    crop = f"PaddyTest-{uid}"

    db = SessionLocal()
    try:
        _seed_test_monthly_series(db, crop, "Palakkad", mandi, months=32, base_price=2800.0)
        monkeypatch.setattr("app.intelligence.forecasting.price_forecaster.today_ist", lambda: date(2026, 8, 31))

        eval_res = price_forecaster_service.evaluate_and_register_models(
            db=db,
            commodity=crop,
            district="Palakkad",
            market=mandi,
            frequency="monthly",
            horizon=3,
            candidate_models=["naive", "seasonal_naive", "moving_average", "ets", "sarima", "xgboost"],
        )
        assert eval_res["status"] == "evaluated"
        assert eval_res["observed_count"] == 32
        registered = eval_res["models_registered"]
        names = {m["model_name"] for m in registered}
        assert {"naive", "seasonal_naive", "moving_average", "ets", "sarima", "xgboost"}.issubset(names)

        # Requirement 10 & 13: Newly trained models must NOT be auto-promoted
        assert all(m["deployment_status"] in ("VALIDATED", "REJECTED") for m in registered)

        # Production /market/forecast must STILL return unavailable before explicit promotion
        unpromoted_fc = client.get(
            "/api/v1/market/forecast",
            params={"crop": crop, "district": "Palakkad", "market": mandi, "frequency": "monthly", "horizon": 3},
        )
        assert unpromoted_fc.status_code == 200
        assert unpromoted_fc.json()["status"] == "unavailable"
        assert unpromoted_fc.json()["expected_price"] is None

        # Existing DL client stays unchanged / fail-closed
        dl_res = dl_forecasting_client.get_price_forecast("Palakkad", crop)
        assert dl_res["status"] == "unavailable"

        # Verify model metrics endpoint returns registered backtest results
        metrics_resp = client.get("/api/v1/models/metrics", params={"commodity": crop, "district": "Palakkad"})
        assert metrics_resp.status_code == 200
        assert metrics_resp.json()["count"] >= 4

        # Promote a passing VALIDATED model explicitly
        passing = [m for m in registered if m["passed_validation_gate"]]
        assert len(passing) >= 1
        best_passing = min(passing, key=lambda x: x["rmse"])
        promoted = price_forecaster_service.promote_model_version(db, best_passing["id"])
        assert promoted.deployment_status == "PROMOTED"

        # Now /market/forecast serves calibrated forecast + uncertainty bounds + stores history
        fc_resp = client.get(
            "/api/v1/market/forecast",
            params={"crop": crop, "district": "Palakkad", "market": mandi, "frequency": "monthly", "horizon": 3},
        )
        assert fc_resp.status_code == 200
        fc_data = fc_resp.json()
        assert fc_data["status"] == "available"
        assert fc_data["expected_price"] > 0
        assert fc_data["lower_prediction_bound"] is not None
        assert fc_data["upper_prediction_bound"] is not None
        assert fc_data["lower_prediction_bound"] <= fc_data["expected_price"] <= fc_data["upper_prediction_bound"]
        assert fc_data["data_quality"] == DataQuality.ESTIMATED.value
        assert "not a guaranteed" in fc_data["disclaimer"].lower()

        # Verify PriceForecastHistory persisted
        hist_count = db.query(PriceForecastHistory).filter(PriceForecastHistory.commodity_name == crop).count()
        assert hist_count >= 1
    finally:
        db.close()


def test_rejected_model_cannot_be_promoted_and_rollback_archives_prior():
    """Rejected models failing validation gates cannot be promoted; new promotion archives prior version."""
    uid = uuid.uuid4().hex[:6]
    db = SessionLocal()
    try:
        rejected = ForecastModelVersion(
            model_name="bad_model",
            model_version=f"v2-bad-{uid}",
            commodity_name=f"Crop-{uid}",
            district="Palakkad",
            market_name="ALL",
            frequency="monthly",
            horizon=6,
            passed_validation_gate=False,
            deployment_status="REJECTED",
        )
        # Manually-seeded versions must now carry sufficient promotion
        # evidence (H5 floors): dataset hash, >= 6 folds, >= 24 observations,
        # and baseline-comparative metrics.
        valid_1 = ForecastModelVersion(
            model_name="naive",
            model_version=f"v2-naive-1-{uid}",
            commodity_name=f"Crop-{uid}",
            district="Palakkad",
            market_name="ALL",
            frequency="monthly",
            horizon=6,
            training_dataset_hash=f"test-hash-{uid}-1",
            observation_count=36,
            backtest_folds=12,
            mae=10.0,
            rmse=12.0,
            baseline_mae=10.0,
            baseline_rmse=12.0,
            passed_validation_gate=True,
            deployment_status="VALIDATED",
        )
        valid_2 = ForecastModelVersion(
            model_name="ets",
            model_version=f"v2-ets-2-{uid}",
            commodity_name=f"Crop-{uid}",
            district="Palakkad",
            market_name="ALL",
            frequency="monthly",
            horizon=6,
            training_dataset_hash=f"test-hash-{uid}-2",
            observation_count=36,
            backtest_folds=12,
            mae=8.0,
            rmse=10.0,
            baseline_mae=10.0,
            baseline_rmse=12.0,
            passed_validation_gate=True,
            deployment_status="VALIDATED",
        )
        db.add_all([rejected, valid_1, valid_2])
        db.commit()
        db.refresh(rejected)
        db.refresh(valid_1)
        db.refresh(valid_2)

        with pytest.raises(ValueError, match="failed the validation gate"):
            price_forecaster_service.promote_model_version(db, rejected.id)

        price_forecaster_service.promote_model_version(db, valid_1.id)
        price_forecaster_service.promote_model_version(db, valid_2.id)
        db.refresh(valid_1)
        db.refresh(valid_2)
        assert valid_1.deployment_status == "ARCHIVED"
        assert valid_2.deployment_status == "PROMOTED"
    finally:
        db.close()

