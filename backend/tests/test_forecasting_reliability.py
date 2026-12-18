"""Regression tests for the forecasting reliability fixes.

Covers: H1 identical evaluation windows, H2 calendar-aligned statistical
fits, H3 availability-date semantics, H4/M8 input hashing + stale-artifact
rejection, H5 promotion floors, M1 fixed-composition ensemble gated against
its constituents, features_used reporting, frequency-specific features,
interval width/Winkler scoring, SHAP/gain explanations, crop mapping, and
duplicate/insufficient-data behaviour. Synthetic data only — these tests
verify mechanics, never real-world accuracy.
"""

import math
import sys
import types
from datetime import date

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.intelligence.constants import SOURCE_DISTRICT_QUERY_MAP
from app.intelligence.evaluation.backtesting import walk_forward_backtest
from app.intelligence.evaluation.model_metrics import compute_forecast_metrics
from app.intelligence.forecasting.models import (
    ETSForecaster,
    LogETSForecaster,
    SARIMAForecaster,
    ValidatedEnsembleForecaster,
    XGBoostForecaster,
    _trailing_contiguous_tail,
)
from app.intelligence.processing.feature_builder import (
    HistoricalSeriesBundle,
    build_causal_features,
    feature_columns_for_frequency,
    load_market_series,
)
from app.intelligence.processing.normalizer import normalize_commodity_name
from app.models.climate import WeatherObservation
from app.models.economics import MarketPriceTrend
from app.models.forecasting import ForecastModelVersion, PriceForecastHistory


# --------------------------------------------------------------------------- #
# Fixtures / synthetic series helpers
# --------------------------------------------------------------------------- #

@pytest.fixture()
def database():
    engine = create_engine("sqlite://")
    for table in (MarketPriceTrend.__table__, WeatherObservation.__table__,
                  ForecastModelVersion.__table__, PriceForecastHistory.__table__):
        table.create(engine)
    with Session(engine) as db:
        yield db
    engine.dispose()


def _monthly_frame(months=48, gap_at=None):
    dates = pd.date_range("2020-01-01", periods=months, freq="MS")
    prices = []
    for i, d in enumerate(dates):
        p = 2500.0 * (1.004 ** i) * (1.0 + 0.15 * math.sin(2 * math.pi * d.month / 12.0)) + 40.0 * math.sin(i * 1.7)
        prices.append(round(p, 2))
    if gap_at is not None:
        prices[gap_at] = float("nan")
    return pd.DataFrame(
        {
            "modal_price": prices,
            "min_price": [p * 0.95 if math.isfinite(p) else float("nan") for p in prices],
            "max_price": [p * 1.05 if math.isfinite(p) else float("nan") for p in prices],
            "arrival_quantity": [100.0 + (i % 7) * 10.0 for i in range(months)],
        },
        index=dates,
    )


def _bundle(df, frequency="monthly"):
    return HistoricalSeriesBundle(
        commodity_name="SyntheticBench", district="Palakkad", market_name="ALL",
        price_unit="quintal", frequency=frequency, series_df=df,
        observed_count=int(df["modal_price"].notna().sum()), total_periods=len(df),
        missing_ratio=float(df["modal_price"].isna().mean()) if len(df) else 1.0,
        dataset_hash="synthetic-test", start_date=df.index.min().date(), end_date=df.index.max().date(),
    )


def _quote(month, **overrides):
    row = dict(
        state="Kerala", district="Palakkad", mandi_name="Market", sector="CROP",
        commodity_name="Banana", price_unit="quintal",
        official_source="AGMARKNET Historical Export",
        observation_date=date(2021 + month // 12, month % 12 + 1, 1),
        modal_price=3000 + 25 * month,
        min_price=2800 + 25 * month,
        max_price=3200 + 25 * month,
        arrival_quantity=100.0,
        validation_status="VALID",
    )
    row.update(overrides)
    return MarketPriceTrend(**row)


# --------------------------------------------------------------------------- #
# H1 — identical evaluation windows; M1 — ensemble vs constituents
# --------------------------------------------------------------------------- #

def test_all_evaluated_models_share_identical_origins_and_folds():
    bt = walk_forward_backtest(
        bundle=_bundle(_monthly_frame(48)),
        weather_df=None,
        horizon=1,
        candidate_models=["naive", "seasonal_naive", "moving_average", "ets", "log_ets", "sarima", "xgboost", "ensemble"],
    )
    assert bt["status"] == "evaluated"
    common = bt["common_evaluation_origins"]
    assert common >= 6
    assert len(bt["common_origin_dates"]) == common
    evaluated = [r for r in bt["results"].values() if r["status"] == "EVALUATED"]
    assert evaluated, "expected at least one evaluated model"
    # The core H1 invariant: identical fold counts for every evaluated model.
    assert {r["backtest_folds"] for r in evaluated} == {common}

    # M1 invariant: a passing ensemble must strictly beat every constituent.
    ensemble = bt["results"]["ensemble"]
    if ensemble["status"] == "EVALUATED" and ensemble["passed_validation_gate"]:
        for c_name in ("log_ets", "sarima", "xgboost"):
            constituent = bt["results"][c_name]
            assert constituent["status"] == "EVALUATED"
            assert ensemble["rmse"] < constituent["rmse"]
            assert ensemble["mae"] <= constituent["mae"]
    if ensemble["status"] == "EVALUATED" and not ensemble["passed_validation_gate"]:
        # Rejection, when due to constituents, must say so explicitly.
        assert "constituent" in ensemble["gate_notes"] or "baseline" in ensemble["gate_notes"]


def test_features_used_reporting_matches_actual_model_inputs():
    bt = walk_forward_backtest(
        bundle=_bundle(_monthly_frame(40)),
        weather_df=None,
        horizon=1,
        candidate_models=["naive", "xgboost", "ensemble"],
    )
    assert bt["status"] == "evaluated"
    xgb_features = bt["results"]["xgboost"]["features_used"]
    assert "price_lag_0" in xgb_features
    assert "origin_year" not in xgb_features  # deliberately excluded from XGBoost fits
    assert "horizon" not in xgb_features
    # Ensemble consumes features via its XGBoost constituent (was mis-reported univariate).
    assert bt["results"]["ensemble"]["features_used"] == xgb_features
    assert bt["results"]["naive"]["features_used"] == ["modal_price"]


# --------------------------------------------------------------------------- #
# H2 — calendar alignment / missing periods in ETS, Log-ETS, SARIMA
# --------------------------------------------------------------------------- #

def test_trailing_contiguous_tail_respects_calendar_gaps():
    s = pd.Series([1.0, 2.0, np.nan, 4.0, 5.0, 6.0, np.nan, np.nan])
    assert list(_trailing_contiguous_tail(s)) == [4.0, 5.0, 6.0]
    assert list(_trailing_contiguous_tail(pd.Series([np.nan, np.nan]))) == []
    assert list(_trailing_contiguous_tail(pd.Series([3.0, 4.0]))) == [3.0, 4.0]


def test_statistical_models_handle_interior_gap_without_misalignment():
    df = _monthly_frame(36, gap_at=10)
    last = float(df["modal_price"].iloc[-1])
    for forecaster in (ETSForecaster(), LogETSForecaster(), SARIMAForecaster()):
        pred = forecaster.fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1)
        assert pred is not None and math.isfinite(pred) and pred > 0
        assert 0.3 * last < pred < 3.0 * last


def test_statistical_models_return_none_when_no_contiguous_tail_is_usable():
    prices = [float("nan")] * 11 + [3000.0]
    df = pd.DataFrame(
        {"modal_price": prices, "min_price": prices, "max_price": prices,
         "arrival_quantity": [100.0] * 12},
        index=pd.date_range("2023-01-01", periods=12, freq="MS"),
    )
    assert ETSForecaster().fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1) is None
    assert LogETSForecaster().fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1) is None
    assert SARIMAForecaster().fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1) is None


def test_sarima_retries_without_disp_when_optimizer_rejects_keyword(monkeypatch):
    """statsmodels <=0.14 + newer SciPy: fit(disp=...) raises TypeError from
    fmin_l_bfgs_b. SARIMA must retry without `disp` on a fresh model instead
    of silently returning None (root cause of sarima=None in older matrices)."""
    import app.intelligence.forecasting.models as fm

    class _DispRejectingSARIMAX:
        def __init__(self, arr, **kwargs):
            self._arr = arr

        def fit(self, disp=None, maxiter=None, **kwargs):
            if disp is not None:
                raise TypeError("fmin_l_bfgs_b() got an unexpected keyword argument 'disp'")
            arr = self._arr

            class _Fit:
                def forecast(self, steps):
                    return [float(arr[-1]) * 1.01] * steps

            return _Fit()

    monkeypatch.setattr(fm, "SARIMAX", _DispRejectingSARIMAX)
    df = _monthly_frame(20)
    pred = SARIMAForecaster().fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1)
    assert pred is not None
    assert pred == pytest.approx(float(df["modal_price"].iloc[-1]) * 1.01)


def test_ets_and_log_ets_fall_back_to_ses_when_holt_winters_fails(monkeypatch):
    """If every Holt-Winters fit raises (dependency/optimizer incompatibility
    on short segments), ETS/Log-ETS use the deterministic SES fallback on the
    same calendar segment instead of returning None. Guard-rejected HW
    forecasts still return None (covered by the existing explosive-forecast
    regression test)."""
    import app.intelligence.forecasting.models as fm

    class _FailingHW:
        def __init__(self, *args, **kwargs):
            pass

        def fit(self, *args, **kwargs):
            raise RuntimeError("optimizer unavailable")

    monkeypatch.setattr(fm, "ExponentialSmoothing", _FailingHW)
    df = _monthly_frame(24)
    last = float(df["modal_price"].iloc[-1])
    for forecaster in (ETSForecaster(), LogETSForecaster()):
        pred = forecaster.fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1)
        assert pred is not None and math.isfinite(pred) and pred > 0
        assert 0.1 * last <= pred <= 5.0 * last


# --------------------------------------------------------------------------- #
# H3 — availability dates prevent timing leakage
# --------------------------------------------------------------------------- #

def test_open_month_is_excluded_from_scoring(monkeypatch):
    monkeypatch.setattr("app.intelligence.evaluation.backtesting.today_ist", lambda: date(2023, 12, 15))
    frame = _monthly_frame()
    def score(df):
        return walk_forward_backtest(bundle=_bundle(df), weather_df=None, horizon=1,
                                     candidate_models=["naive"])["results"]["naive"]
    assert score(frame)["residuals"] == score(frame.iloc[:-1])["residuals"]


def test_availability_dates_are_period_end():
    monthly = build_causal_features(_monthly_frame(6), frequency="monthly", horizon=1)
    jan = monthly.iloc[0]
    assert jan["origin_date"] == date(2020, 1, 1)
    assert jan["available_date"] == date(2020, 1, 31)       # knowable only at month-end
    assert jan["target_available_date"] == date(2020, 2, 29)  # 2020 is a leap year

    weekly_dates = pd.date_range("2024-01-01", periods=4, freq="W-MON")  # Mondays
    weekly_df = pd.DataFrame(
        {"modal_price": [100.0, 110.0, 120.0, 130.0], "min_price": [95.0] * 4,
         "max_price": [105.0] * 4, "arrival_quantity": [10.0] * 4},
        index=weekly_dates,
    )
    weekly = build_causal_features(weekly_df, frequency="weekly", horizon=1)
    assert weekly.iloc[0]["available_date"] == date(2024, 1, 7)  # Monday + 6 days

    daily_dates = pd.date_range("2024-01-01", periods=4, freq="D")
    daily_df = pd.DataFrame(
        {"modal_price": [100.0, 110.0, 120.0, 130.0], "min_price": [95.0] * 4,
         "max_price": [105.0] * 4, "arrival_quantity": [10.0] * 4},
        index=daily_dates,
    )
    daily = build_causal_features(daily_df, frequency="daily", horizon=1)
    assert daily.iloc[0]["available_date"] == date(2024, 1, 1)  # daily aggregates are same-day


def test_weather_within_origin_period_is_included_at_availability():
    df = _monthly_frame(6)
    w_dates = pd.date_range("2020-01-01", "2020-06-30", freq="D")
    rain = pd.Series(0.0, index=w_dates)
    rain.loc[pd.Timestamp("2020-01-20")] = 999.0  # inside January, after its period-start label
    weather = pd.DataFrame({
        "observation_date": w_dates,
        "rainfall_mm": rain.to_numpy(),
        "temp_mean_c": [28.0] * len(w_dates),
        "et0_evapotranspiration_mm": [4.0] * len(w_dates),
        "soil_moisture_0_to_7cm": [0.2] * len(w_dates),
    })
    feat = build_causal_features(df, frequency="monthly", horizon=1, weather_df=weather)
    jan_row = feat.iloc[0]
    assert jan_row["available_date"] == date(2020, 1, 31)
    assert jan_row["weather_rain_sum_30d"] == 999.0


# --------------------------------------------------------------------------- #
# Frequency-specific features
# --------------------------------------------------------------------------- #

def test_frequency_specific_feature_columns():
    assert "price_lag_52" in feature_columns_for_frequency("weekly")
    assert "price_lag_12" not in feature_columns_for_frequency("weekly")
    assert "price_lag_30" in feature_columns_for_frequency("daily")
    assert "price_lag_12" in feature_columns_for_frequency("monthly")
    assert "price_lag_52" not in feature_columns_for_frequency("monthly")

    weekly_dates = pd.date_range("2023-01-02", periods=60, freq="W-MON")  # Mondays
    weekly_df = pd.DataFrame(
        {"modal_price": [2000.0 + i for i in range(60)], "min_price": [1900.0] * 60,
         "max_price": [2100.0] * 60, "arrival_quantity": [50.0] * 60},
        index=weekly_dates,
    )
    feat = build_causal_features(weekly_df, frequency="weekly", horizon=2)
    assert "price_lag_52" in feat.columns
    assert "rolling_mean_52" in feat.columns
    assert "target_doy_sin" in feat.columns and "target_doy_cos" in feat.columns


# --------------------------------------------------------------------------- #
# Interval reliability metrics (width / Winkler)
# --------------------------------------------------------------------------- #

def test_interval_width_and_winkler_score():
    m = compute_forecast_metrics(
        actuals=[100.0, 130.0],
        predictions=[100.0, 110.0],
        lowers=[90.0, 90.0],
        uppers=[110.0, 120.0],
    )
    # fold 1 inside: width 20, winkler 20; fold 2 above: width 30 + 10*(130-120)=130
    assert m["interval_coverage"] == 50.0
    assert m["mean_interval_width"] == 25.0
    assert m["winkler_score"] == 75.0


# --------------------------------------------------------------------------- #
# M1 — fixed ensemble composition
# --------------------------------------------------------------------------- #

def test_ensemble_requires_all_three_constituents():
    # 14 monthly points: Log-ETS and SARIMA can fit (>= 12) but XGBoost
    # cannot (< 18 valid rows). The old ">= 2 constituents" rule returned a
    # two-model mean here; the fixed-composition ensemble must return None.
    df = _monthly_frame(14)
    assert LogETSForecaster().fit_predict(df, pd.DataFrame(), pd.Series(dtype=float), "monthly", 1) is not None
    assert XGBoostForecaster().fit_predict(df, build_causal_features(df, "monthly", 1),
                                            build_causal_features(df, "monthly", 1).iloc[-1], "monthly", 1) is None
    assert ValidatedEnsembleForecaster().fit_predict(
        df, build_causal_features(df, "monthly", 1),
        build_causal_features(df, "monthly", 1).iloc[-1], "monthly", 1) is None


# --------------------------------------------------------------------------- #
# SHAP / gain explanations for XGBoost
# --------------------------------------------------------------------------- #

def test_xgboost_explain_prediction_matches_fit_predict():
    dates = pd.date_range("2022-01-01", periods=36, freq="MS")
    # Seasonal + trend + wiggle: log-returns vary, so the model actually
    # splits (a pure geometric series has constant returns and zero gain).
    prices = [
        3000.0 * (1.008 ** i) * (1.0 + 0.18 * math.sin(2 * math.pi * d.month / 12.0)) + 60.0 * math.sin(i * 2.3)
        for i, d in enumerate(dates)
    ]
    df = pd.DataFrame({
        "modal_price": prices,
        "min_price": [p * 0.95 for p in prices],
        "max_price": [p * 1.05 for p in prices],
        "arrival_quantity": [100.0] * 36,
    }, index=dates)
    feat = build_causal_features(df, frequency="monthly", horizon=1)
    cutoff = 30
    origin_row = feat.iloc[cutoff]
    # Availability-correct training slice (H3).
    train_slice = feat[feat["target_available_date"] <= origin_row["available_date"]]
    forecaster = XGBoostForecaster()
    pred = forecaster.fit_predict(df.iloc[: cutoff + 1], train_slice, origin_row, "monthly", 1)
    explanation = forecaster.explain_prediction(df.iloc[: cutoff + 1], train_slice, origin_row, "monthly", 1)

    assert pred is not None
    assert explanation["status"] == "available"
    assert explanation["method"] in ("shap_tree_explainer", "xgboost_gain_importance_fallback")
    # Deterministic refit: explained prediction must match the forecast.
    assert explanation["prediction"] == pytest.approx(pred, rel=1e-9)
    if explanation["method"] == "shap_tree_explainer":
        assert explanation["top_positive"] or explanation["top_negative"]
    else:
        # Gain fallback must be labelled as such (never presented as SHAP).
        assert explanation["top_features"]
        assert all("gain_share" in item for item in explanation["top_features"])


def test_xgboost_explain_uses_shap_when_available(monkeypatch):
    class _FakeExplanation:
        def __init__(self, values, base_values):
            self.values = values
            self.base_values = base_values

    class _FakeTreeExplainer:
        def __init__(self, booster):
            self.booster = booster

        def __call__(self, x_df):
            n = x_df.shape[1]
            return _FakeExplanation(np.linspace(0.05, -0.05, n).reshape(1, -1), np.array([0.001]))

    fake_shap = types.ModuleType("shap")
    fake_shap.TreeExplainer = _FakeTreeExplainer
    monkeypatch.setitem(sys.modules, "shap", fake_shap)

    dates = pd.date_range("2022-01-01", periods=36, freq="MS")
    prices = [2000.0 * (1.02 ** i) for i in range(36)]
    df = pd.DataFrame({
        "modal_price": prices, "min_price": [p * 0.95 for p in prices],
        "max_price": [p * 1.05 for p in prices], "arrival_quantity": [100.0] * 36,
    }, index=dates)
    feat = build_causal_features(df, frequency="monthly", horizon=1)
    origin_row = feat.iloc[30]
    train_slice = feat[feat["target_available_date"] <= origin_row["available_date"]]
    explanation = XGBoostForecaster().explain_prediction(
        df.iloc[:31], train_slice, origin_row, "monthly", 1)

    assert explanation["status"] == "available"
    assert explanation["method"] == "shap_tree_explainer"
    assert explanation["base_value_log_return"] == pytest.approx(0.001)
    assert explanation["top_positive"][0]["contribution_log_return"] == pytest.approx(0.05)
    assert explanation["top_negative"][0]["contribution_log_return"] == pytest.approx(-0.05)


# --------------------------------------------------------------------------- #
# H4/M8 — input hashing, duplicates, stale-artifact rejection (DB-backed)
# --------------------------------------------------------------------------- #

def test_dataset_hash_covers_arrivals_and_min_max_inputs(database):
    database.add_all([_quote(m, arrival_quantity=100.0) for m in range(30)])
    database.commit()
    bundle1 = load_market_series(database, commodity="Banana", district="Palakkad",
                                 price_unit="quintal", frequency="monthly")
    assert bundle1 is not None
    rows = database.query(MarketPriceTrend).all()
    for row in rows:
        row.arrival_quantity = 250.0
    database.commit()
    bundle2 = load_market_series(database, commodity="Banana", district="Palakkad",
                                 price_unit="quintal", frequency="monthly")
    # Modal series unchanged, but arrivals (an XGBoost input) changed -> hash must change.
    assert bundle2.dataset_hash != bundle1.dataset_hash


def test_duplicate_observations_same_period_count_once_and_weight_by_arrival(database):
    # Two mandi rows in the same month: monthly modal is arrival-weighted.
    database.add(_quote(0, modal_price=1000.0, arrival_quantity=100.0))
    database.add(_quote(0, modal_price=2000.0, arrival_quantity=300.0))
    database.commit()
    bundle = load_market_series(database, commodity="Banana", district="Palakkad",
                                price_unit="quintal", frequency="monthly")
    assert bundle is not None
    assert bundle.observed_count == 1  # duplicate period counted once
    jan_value = float(bundle.series_df["modal_price"].iloc[0])
    assert jan_value == pytest.approx((1000.0 * 100 + 2000.0 * 300) / 400.0)


def test_serving_rejects_stale_model_after_dataset_changes(database, monkeypatch):
    monkeypatch.setattr("app.intelligence.forecasting.price_forecaster.today_ist", lambda: date(2023, 12, 31))
    from app.intelligence.forecasting.price_forecaster import price_forecaster_service

    database.add_all([_quote(m) for m in range(36)])
    database.commit()
    result = price_forecaster_service.evaluate_and_register_models(
        database, commodity="Banana", district="Palakkad", frequency="monthly", horizon=1,
        candidate_models=["naive", "seasonal_naive", "moving_average", "ets", "log_ets", "sarima", "xgboost", "ensemble"],
    )
    assert result["status"] == "evaluated"
    passing = [m for m in result["models_registered"] if m["passed_validation_gate"]]
    assert passing, "expected at least one validated candidate on 36 synthetic months"
    best = min(passing, key=lambda m: m["rmse"])
    price_forecaster_service.promote_model_version(database, best["id"])

    fresh = price_forecaster_service.forecast_harvest_price(
        database, commodity="Banana", district="Palakkad", frequency="monthly", horizon=1, persist_history=False)
    assert fresh["status"] == "available"

    database.add(_quote(36))  # one new month changes the training inputs
    database.commit()
    stale = price_forecaster_service.forecast_harvest_price(
        database, commodity="Banana", district="Palakkad", frequency="monthly", horizon=1, persist_history=False)
    assert stale["status"] == "unavailable"
    assert "Stale model artifact" in stale["reason"]
    assert stale["expected_price"] is None


def test_insufficient_history_is_unavailable_not_promoted(database):
    from app.intelligence.forecasting.price_forecaster import price_forecaster_service

    database.add_all([_quote(m) for m in range(5)])
    database.commit()
    result = price_forecaster_service.evaluate_and_register_models(
        database, commodity="Banana", district="Palakkad", frequency="monthly", horizon=1)
    assert result["status"] == "unavailable"
    assert result["models_registered"] == []


def test_walk_forward_unavailable_on_too_short_series():
    # 5 observed periods is below the >= 6 minimum for walk-forward evaluation.
    bt = walk_forward_backtest(bundle=_bundle(_monthly_frame(5)), weather_df=None, horizon=1)
    assert bt["status"] == "unavailable"


# --------------------------------------------------------------------------- #
# H5 — promotion floors enforced inside promote_model_version
# --------------------------------------------------------------------------- #

def _version(**overrides):
    base = dict(
        model_name="ets", model_version="v-test", commodity_name="Banana",
        district="Palakkad", market_name="ALL", frequency="monthly", horizon=1,
        training_dataset_hash="hash-1", observation_count=36, backtest_folds=12,
        mae=8.0, rmse=10.0, baseline_mae=10.0, baseline_rmse=12.0,
        passed_validation_gate=True, deployment_status="VALIDATED",
    )
    base.update(overrides)
    return ForecastModelVersion(**base)


def test_promotion_floors_reject_thin_or_unbound_evidence(database):
    from app.intelligence.forecasting.price_forecaster import price_forecaster_service

    cases = [
        (dict(backtest_folds=3), "folds"),
        (dict(observation_count=10), "observations"),
        (dict(training_dataset_hash=None), "dataset hash"),
        (dict(rmse=15.0), "baseline"),  # worse than baseline RMSE=12
        (dict(mae=11.0), "baseline"),   # worse than baseline MAE=10
    ]
    for overrides, pattern in cases:
        version = _version(model_version=f"v-{pattern}-{abs(hash(str(overrides))) % 10**6}", **overrides)
        database.add(version)
        database.commit()
        with pytest.raises(ValueError, match=pattern):
            price_forecaster_service.promote_model_version(database, version.id)
        database.delete(version)
        database.commit()

    sufficient = _version(model_version="v-sufficient")
    database.add(sufficient)
    database.commit()
    promoted = price_forecaster_service.promote_model_version(database, sufficient.id)
    assert promoted.deployment_status == "PROMOTED"


# --------------------------------------------------------------------------- #
# Crop / district mapping consistency
# --------------------------------------------------------------------------- #

def test_groundnut_and_peanut_map_to_canonical_groundnut():
    assert normalize_commodity_name("Groundnut") == "Groundnut"
    assert normalize_commodity_name("groundnut") == "Groundnut"
    assert normalize_commodity_name("Peanut") == "Groundnut"
    assert normalize_commodity_name("peanuts") == "Groundnut"
    # Existing separation guarantees are preserved.
    assert normalize_commodity_name("Paddy") == "Paddy (Dhan) Common"
    assert normalize_commodity_name("Rice") == "Rice"
    assert SOURCE_DISTRICT_QUERY_MAP["ernakulam"] == "Ernakulam"
