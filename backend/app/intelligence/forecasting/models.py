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
                last_obs = float(arr[-1])
                if math.isfinite(val) and last_obs > 0 and (0.1 * last_obs <= val <= 5.0 * last_obs):
                    return max(0.0, val)
            except Exception:
                return None
        return None


class LogETSForecaster(BasePriceForecaster):
    """Log-space Holt-Winters / damped-trend ETS with training-only AIC selection."""
    name = "log_ets"
    min_observations = 12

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
        observed = observed[observed > 0]
        if len(observed) < self.min_observations:
            return None
        s = SEASONAL_PERIOD.get(frequency, 12)
        log_arr = np.log(observed.to_numpy(dtype=float))
        last_obs = float(observed.iloc[-1])

        configs = [(False, False), (True, False)]
        if len(log_arr) >= 2 * s and series_df["modal_price"].isna().mean() <= 0.10:
            configs.extend([(True, True), (False, True)])

        best_fit = None
        best_aic = float("inf")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for use_trend, use_seasonal in configs:
                try:
                    model = ExponentialSmoothing(
                        log_arr,
                        trend="add" if use_trend else None,
                        damped_trend=True if use_trend else False,
                        seasonal="add" if use_seasonal else None,
                        seasonal_periods=s if use_seasonal else None,
                        initialization_method="estimated",
                    )
                    fit = model.fit(optimized=True)
                    if math.isfinite(fit.aic) and fit.aic < best_aic:
                        best_aic = fit.aic
                        best_fit = fit
                except Exception:
                    continue
            if best_fit is None:
                return None
            try:
                val = float(np.exp(best_fit.forecast(horizon)[-1]))
                if math.isfinite(val) and last_obs > 0 and (0.1 * last_obs <= val <= 5.0 * last_obs):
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
    """Direct multi-horizon XGBoost predicting stationary log-returns from causal relative features.

    Predicting log(P_{t+h} / P_t) avoids the tree extrapolation ceiling when market prices
    exceed historical highs seen during training.
    """
    name = "xgboost"
    min_observations = 18

    @staticmethod
    def _build_relative_features(
        frame: pd.DataFrame,
        candidate_cols: List[str],
    ) -> pd.DataFrame:
        p0 = frame["price_lag_0"].astype(float)
        rel = pd.DataFrame(index=frame.index)
        for col in candidate_cols:
            if col == "price_lag_0":
                continue
            vals = frame[col].astype(float)
            if col.startswith("price_lag_") or col.startswith("rolling_mean_") or col.startswith("rolling_median_"):
                ratio = vals.where(vals > 0) / p0.where(p0 > 0)
                rel[f"{col}_logrel"] = np.log(ratio.where(ratio > 0))
            elif col == "rolling_std_3":
                rel[col] = vals / p0.where(p0 > 0)
            else:
                rel[col] = vals
        return rel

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
        valid_train = valid_train[(valid_train["target_price"] > 0) & (valid_train["price_lag_0"] > 0)]
        origin_p0 = origin_feature_row.get("price_lag_0")
        if len(valid_train) < self.min_observations or pd.isna(origin_p0) or float(origin_p0) <= 0:
            return None

        candidate_cols = [
            c for c in FEATURE_COLUMNS_BASE + WEATHER_FEATURE_COLUMNS
            if c in valid_train.columns and c in origin_feature_row.index
        ]
        if not candidate_cols:
            return None

        X_train = self._build_relative_features(valid_train, candidate_cols)
        if X_train.empty:
            return None

        # Impute missing lag/weather columns strictly with training-set medians (zero leakage)
        train_medians = X_train.median().fillna(0.0)
        X_train = X_train.fillna(train_medians)

        origin_df = pd.DataFrame([origin_feature_row[candidate_cols]])
        x_pred_df = self._build_relative_features(origin_df, candidate_cols).reindex(columns=X_train.columns).fillna(train_medians)

        y_log_ret = np.log(
            valid_train["target_price"].astype(float).to_numpy()
            / valid_train["price_lag_0"].astype(float).to_numpy()
        )
        origin_price = float(origin_p0)

        try:
            model = XGBRegressor(
                n_estimators=80,
                max_depth=2,
                learning_rate=0.05,
                min_child_weight=5,
                reg_lambda=10.0,
                subsample=0.8,
                colsample_bytree=0.8,
                objective="reg:squarederror",
                random_state=42,
                n_jobs=1,
            )
            model.fit(X_train.to_numpy(), y_log_ret)
            pred_log_ret = float(model.predict(x_pred_df.to_numpy())[0])
            if not math.isfinite(pred_log_ret):
                return None
            # Bound extreme single-step log returns symmetrically (exp(-1)=0.37x .. exp(1)=2.72x).
            pred = origin_price * math.exp(max(-1.0, min(1.0, pred_log_ret)))
            if math.isfinite(pred):
                return max(0.0, pred)
        except Exception:
            return None
        return None


class ValidatedEnsembleForecaster(BasePriceForecaster):
    """Median ensemble combining Log-ETS, SARIMA, and log-return XGBoost when available."""
    name = "ensemble"
    min_observations = 12

    def fit_predict(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
    ) -> Optional[float]:
        candidates = [LogETSForecaster(), SARIMAForecaster(), XGBoostForecaster()]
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
    "log_ets": LogETSForecaster(),
    "sarima": SARIMAForecaster(),
    "xgboost": XGBoostForecaster(),
    "ensemble": ValidatedEnsembleForecaster(),
}

