"""Regression tests for forecasting engine refinements (Rice separation, dense window, Log-ETS, log-return XGBoost)."""

import math
from datetime import date, datetime, timezone
import uuid

import pandas as pd

from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality
from app.intelligence.forecasting.learning import market_readiness
from app.intelligence.forecasting.models import (
    ETSForecaster,
    LogETSForecaster,
    MODEL_REGISTRY,
    XGBoostForecaster,
)
from app.intelligence.ingestion.market_ingestor import MarketIngestor
from app.intelligence.processing.feature_builder import (
    build_causal_features,
    load_market_series,
    select_latest_dense_window,
    select_latest_dense_window_mask,
)
from app.intelligence.processing.normalizer import normalize_commodity_name


def test_rice_is_not_aliased_to_unmilled_paddy():
    """Milled rice prices must never be conflated with unmilled Paddy (Dhan) Common."""
    assert normalize_commodity_name("Rice") == "Rice"
    assert normalize_commodity_name("rice") == "rice"
    assert normalize_commodity_name("Paddy") == "Paddy (Dhan) Common"
    assert normalize_commodity_name("paddy(dhan)(common)") == "Paddy (Dhan) Common"


def test_latest_dense_window_trims_sparse_prefix_without_interpolating():
    # 20 sparse prefix months (only 2 observed), followed by 30 contiguous observed months with 1 interior gap
    flags = [True, False, False, False, False, False, False, False, False, False,
             True, False, False, False, False, False, False, False, False, False]
    tail = [True] * 30
    tail[10] = False  # interior gap must be preserved
    start = select_latest_dense_window_mask(flags + tail, min_observations=24, max_missing_ratio=0.20)
    # Walks backward into the sparse prefix while trailing density stays <= 20% missing (60% max gap not hit early).
    assert start > 0
    sub = (flags + tail)[start:]
    assert sum(sub) >= 24
    assert (1.0 - sum(sub) / len(sub)) <= 0.20

    idx = pd.date_range("2022-01-01", periods=len(flags) + len(tail), freq="MS")
    prices = [2500.0 if f else float("nan") for f in (flags + tail)]
    df = pd.DataFrame({"modal_price": prices}, index=idx)
    trimmed = select_latest_dense_window(df, min_observations=24, max_missing_ratio=0.20)
    assert trimmed["modal_price"].isna().sum() >= 1  # interior NaN is preserved, never interpolated

    # Short series (< 24 obs) and already-dense series return index 0 unchanged
    assert select_latest_dense_window_mask([True] * 10 + [False] * 10, min_observations=24, max_missing_ratio=0.20) == 0
    assert select_latest_dense_window_mask([True] * 25, min_observations=24, max_missing_ratio=0.20) == 0


def test_market_readiness_matches_dense_trailing_window_rule():
    uid = uuid.uuid4().hex[:6]
    crop = f"DenseCrop-{uid}"
    district = "Palakkad"
    ingestor = MarketIngestor()
    records = []
    # Two sparse old observations (2015, 2016) followed by 30 consecutive monthly observations ending mid-2026
    sparse_dates = [date(2015, 1, 1), date(2016, 1, 1)]
    dense_dates = [(pd.Timestamp("2024-01-01") + pd.DateOffset(months=i)).date() for i in range(30)]
    for obs_d in sparse_dates + dense_dates:
        records.append({
            "commodity_name": crop,
            "district": district,
            "state": "Kerala",
            "mandi_name": f"DenseMandi-{uid}",
            "modal_price": 4000.0,
            "min_price": 3800.0,
            "max_price": 4200.0,
            "price_unit": "quintal",
            "observation_date": obs_d.isoformat(),
            "official_source": "DenseWindowTest",
            "fetched_at": datetime.now(timezone.utc),
            "is_live": False,
            "data_quality": DataQuality.HISTORICAL.value,
        })
    with SessionLocal() as db:
        ingestor.ingest_records(db, records, job_name="dense_window_test")
        scopes = [s for s in market_readiness(db, [district]) if s["commodity"] == crop]
        assert len(scopes) == 1
        assert scopes[0]["ready"] is True
        bundle = load_market_series(db, commodity=crop, district=district, price_unit="quintal", frequency="monthly")
        assert bundle is not None
        assert bundle.observed_count == scopes[0]["months"]
        assert bundle.total_periods == scopes[0]["span"]
        assert bundle.missing_ratio <= 0.20


def test_xgboost_log_return_extrapolates_above_training_high():
    dates = pd.date_range("2022-01-01", periods=36, freq="MS")
    # Strict upward geometric trend (+3%/month): test origin exceeds every training price
    prices = [2000.0 * (1.03 ** i) for i in range(36)]
    df = pd.DataFrame({
        "modal_price": prices,
        "min_price": [p * 0.95 for p in prices],
        "max_price": [p * 1.05 for p in prices],
        "arrival_quantity": [100.0] * 36,
    }, index=dates)
    feat = build_causal_features(df, frequency="monthly", horizon=1)
    cutoff = 30
    origin_row = feat.iloc[cutoff]
    train_slice = feat[feat["target_date"] <= origin_row["origin_date"]]
    pred = XGBoostForecaster().fit_predict(df.iloc[: cutoff + 1], train_slice, origin_row, "monthly", 1)
    max_train_price = float(df["modal_price"].iloc[: cutoff + 1].max())
    assert pred is not None and math.isfinite(pred)
    # Raw-level trees cannot exceed max_train_price; log-return XGBoost extrapolates above it.
    assert pred > max_train_price * 0.99


def test_log_ets_registered_and_forecasts_multiplicative_seasonal_series():
    assert "log_ets" in MODEL_REGISTRY
    dates = pd.date_range("2023-01-01", periods=36, freq="MS")
    prices = [3000.0 * (1.015 ** i) * (1.0 + 0.12 * math.sin(2.0 * math.pi * d.month / 12.0)) for i, d in enumerate(dates)]
    df = pd.DataFrame({"modal_price": prices}, index=dates)
    pred = LogETSForecaster().fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1)
    assert pred is not None and math.isfinite(pred) and 0.5 * prices[-1] < pred < 2.0 * prices[-1]


def test_ets_rejects_explosive_forecast(monkeypatch):
    class _ExplodingFit:
        def forecast(self, horizon):
            return [999999.0]

    class _ExplodingModel:
        def __init__(self, *args, **kwargs):
            pass

        def fit(self, *args, **kwargs):
            return _ExplodingFit()

    monkeypatch.setattr("app.intelligence.forecasting.models.ExponentialSmoothing", _ExplodingModel)
    dates = pd.date_range("2024-01-01", periods=24, freq="MS")
    df = pd.DataFrame({"modal_price": [4000.0] * 24}, index=dates)
    assert ETSForecaster().fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1) is None
