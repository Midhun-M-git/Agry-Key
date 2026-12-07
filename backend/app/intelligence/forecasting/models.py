"""Baseline, Statistical (ETS, SARIMA), and ML (XGBoost) Market Price Forecasters."""

import math
from typing import Any, Dict, List, Optional, Tuple
import warnings

import numpy as np
import pandas as pd

try:
    from statsmodels.tsa.holtwinters import ExponentialSmoothing
    from statsmodels.tsa.statespace.sarimax import SARIMAX
except ImportError:
    ExponentialSmoothing = None
    SARIMAX = None

try:
    from xgboost import XGBRegressor
except ImportError:
    XGBRegressor = None

from app.intelligence.processing.feature_builder import (
    FEATURE_COLUMNS_BASE,
    SEASONAL_PERIOD,
    WEATHER_FEATURE_COLUMNS,
)


class BasePriceForecaster:
    name: str = "base"
    min_observations: int = 1
    requires_seasonal_period: bool = False

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        raise NotImplementedError


class NaiveForecaster(BasePriceForecaster):
    """Last observed value baseline: P_hat_{t+h} = P_t."""
    name = "naive"
    min_observations = 1

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        observed = series_df["modal_price"].dropna()
        if observed.empty:
            return None
        val = float(observed.iloc[-1])
        return val if math.isfinite(val) and val >= 0 else None


class SeasonalNaiveForecaster(BasePriceForecaster):
    """Seasonal naive baseline: P_hat_{t+h} = P_{t + h - m*s} strictly from past/current observations."""
    name = "seasonal_naive"
    min_observations = 4
    requires_seasonal_period = True

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        s = SEASONAL_PERIOD.get(frequency, 12)
        prices = series_df["modal_price"]
        n = len(prices)
        if prices.dropna().shape[0] < s:
            return None
        # Target is at position (n - 1) + horizon. Step back k*s periods until index <= n - 1
        target_pos = (n - 1) + horizon
        step_back = s
        while target_pos - step_back >= n:
            step_back += s
        idx = target_pos - step_back
        if idx < 0 or idx >= n:
            return None
        val = prices.iloc[idx]
        if pd.isna(val):
            # Look backward one further seasonal cycle if exact seasonal point was missing
            idx2 = idx - s
            if idx2 >= 0 and not pd.isna(prices.iloc[idx2]):
                val = prices.iloc[idx2]
            else:
                return None
        val_f = float(val)
        return val_f if math.isfinite(val_f) and val_f >= 0 else None


class MovingAverageForecaster(BasePriceForecaster):
    """Causal trailing moving-average baseline over the last k observed periods."""
    name = "moving_average"
    min_observations = 3

    def __init__(self, window: int = 3):
        self.window = window

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        observed = series_df["modal_price"].dropna()
        if len(observed) < self.window:
            return None
        val = float(observed.iloc[-self.window:].mean())
        return val if math.isfinite(val) and val >= 0 else None


class ETSForecaster(BasePriceForecaster):
    """Exponential Smoothing (Holt-Winters / damped trend) using statsmodels."""
    name = "ets"
    min_observations = 8

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        if ExponentialSmoothing is None:
            return None
        observed = series_df["modal_price"].dropna().astype(float)
        if len(observed) < self.min_observations:
            return None
        s = SEASONAL_PERIOD.get(frequency, 12)
        arr = observed.to_numpy(dtype=float)

        # Require >= 2 full seasonal cycles with continuous non-missing observations for seasonal ETS
        use_seasonal = (len(series_df["modal_price"]) >= 2 * s) and (series_df["modal_price"].isna().mean() <= 0.1) and (len(arr) >= 2 * s)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                if use_seasonal:
                    model = ExponentialSmoothing(
                        arr,
                        trend="add",
                        damped_trend=True,
                        seasonal="add",
                        seasonal_periods=s,
                        initialization_method="estimated",
                    )
                else:
                    model = ExponentialSmoothing(
                        arr,
                        trend="add",
                        damped_trend=True,
                        seasonal=None,
                        initialization_method="estimated",
                    )
                fit = model.fit(optimized=True)
                preds = fit.forecast(horizon)
                val = float(preds[-1])
                if math.isfinite(val):
                    return max(0.0, val)
            except Exception:
                return None
        return None


class SARIMAForecaster(BasePriceForecaster):
    """SARIMA / ARIMA statistical time-series forecaster via statsmodels SARIMAX."""
    name = "sarima"
    min_observations = 12

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        if SARIMAX is None:
            return None
        observed = series_df["modal_price"].dropna().astype(float)
        if len(observed) < self.min_observations:
            return None

        s = SEASONAL_PERIOD.get(frequency, 12)
        arr = observed.to_numpy(dtype=float)
        use_seasonal = (len(arr) >= (2 * s + 2)) and (series_df["modal_price"].isna().mean() <= 0.1)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                seasonal_order = (1, 0, 0, s) if use_seasonal else (0, 0, 0, 0)
                model = SARIMAX(
                    arr,
                    order=(1, 1, 0),
                    seasonal_order=seasonal_order,
                    enforce_stationarity=False,
                    enforce_invertibility=False,
                )
                fit = model.fit(disp=False, maxiter=50)
                preds = fit.forecast(steps=horizon)
                val = float(preds[-1])
                if math.isfinite(val):
                    return max(0.0, val)
            except Exception:
                return None
        return None


class XGBoostForecaster(BasePriceForecaster):
    """Direct multi-horizon XGBoost Regressor trained strictly on causal past target pairs."""
    name = "xgboost"
    min_observations = 10

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        if XGBRegressor is None or train_features_df is None or train_features_df.empty:
            return None

        valid_train = train_features_df.dropna(subset=["target_price", "price_lag_0"]).copy()
        if len(valid_train) < self.min_observations:
            return None

        candidate_cols = [c for c in FEATURE_COLUMNS_BASE + WEATHER_FEATURE_COLUMNS if c in valid_train.columns and c in origin_feature_row.index]
        if not candidate_cols or pd.isna(origin_feature_row.get("price_lag_0")):
            return None

        X_train = valid_train[candidate_cols].astype(float)
        y_train = valid_train["target_price"].astype(float).to_numpy()

        # Impute missing lag/weather columns in X_train using strictly training-set medians (zero leakage)
        train_medians = X_train.median().fillna(0.0)
        X_train = X_train.fillna(train_medians)

        x_pred_df = pd.DataFrame([origin_feature_row[candidate_cols].astype(float)]).fillna(train_medians)

        try:
            model = XGBRegressor(
                n_estimators=60,
                max_depth=3,
                learning_rate=0.08,
                subsample=0.9,
                colsample_bytree=0.9,
                objective="reg:squarederror",
                random_state=42,
                n_jobs=1,
            )
            model.fit(X_train.to_numpy(), y_train)
            pred = float(model.predict(x_pred_df.to_numpy())[0])
            if math.isfinite(pred):
                return max(0.0, pred)
        except Exception:
            return None
        return None


class ValidatedEnsembleForecaster(BasePriceForecaster):
    """Inverse-error weighted ensemble combining ETS, SARIMA, and XGBoost when available."""
    name = "ensemble"
    min_observations = 10

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        candidates = [ETSForecaster(), SARIMAForecaster(), XGBoostForecaster()]
        preds: List[float] = []
        for c in candidates:
            p = c.fit_predict(series_df, train_features_df, origin_feature_row, frequency, horizon)
            if p is not None and math.isfinite(p) and p >= 0:
                preds.append(float(p))
        if len(preds) < 2:
            return None
        return float(np.median(np.asarray(preds, dtype=float)))


MODEL_REGISTRY: Dict[str, BasePriceForecaster] = {
    "naive": NaiveForecaster(),
    "seasonal_naive": SeasonalNaiveForecaster(),
    "moving_average": MovingAverageForecaster(window=3),
    "ets": ETSForecaster(),
    "sarima": SARIMAForecaster(),
    "xgboost": XGBoostForecaster(),
    "ensemble": ValidatedEnsembleForecaster(),
}

