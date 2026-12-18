"""Baseline, Statistical (ETS, SARIMA), and ML (XGBoost) Market Price Forecasters."""

import contextlib
import io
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
    SEASONAL_PERIOD,
    WEATHER_FEATURE_COLUMNS,
    feature_columns_for_frequency,
)


def _trailing_contiguous_tail(prices: pd.Series) -> np.ndarray:
    """Values of the trailing run of consecutive, finite observations.

    Statistical time-series models (ETS/SARIMA) assume equally spaced steps.
    Fitting them on a NaN-compacted series silently redefines the seasonal
    period whenever interior periods are missing. Fitting only on the
    trailing gap-free segment keeps every step exactly one calendar period,
    so seasonal lag ``s`` always means the same calendar offset.
    """
    values = prices.to_numpy(dtype=float) if len(prices) else np.array([], dtype=float)
    end = len(values)
    while end > 0 and not math.isfinite(values[end - 1]):
        end -= 1
    start = end
    while start > 0 and math.isfinite(values[start - 1]):
        start -= 1
    return values[start:end]


def _simple_exp_smoothing_forecast(values: np.ndarray) -> Optional[float]:
    """Flat level forecast from simple exponential smoothing.

    Fallback used only when every Holt-Winters fit *fails* (exception) —
    e.g. statsmodels/scipy optimiser incompatibilities on short segments
    in some dependency combinations. The smoothing constant is chosen by
    minimising one-step SSE on the training segment only (no future data).
    Forecasts that fit successfully but are rejected by the plausibility
    guard do **not** fall back to this helper; guard rejection stays `None`.
    """
    arr = np.asarray(values, dtype=float)
    arr = arr[np.isfinite(arr)]
    if len(arr) == 0:
        return None
    best_level: Optional[float] = None
    best_sse = float("inf")
    for alpha in (0.05 * i for i in range(1, 20)):
        level = float(arr[0])
        sse = 0.0
        for v in arr[1:]:
            err = float(v) - level
            sse += err * err
            level = alpha * float(v) + (1.0 - alpha) * level
        if sse < best_sse:
            best_sse = sse
            best_level = level
    return best_level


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
        # Fit only on the trailing gap-free calendar segment: ETS assumes
        # equally spaced steps, so interior missing periods must not be
        # compacted away (that would misalign the seasonal period).
        arr = _trailing_contiguous_tail(series_df["modal_price"])
        if len(arr) < self.min_observations:
            return None
        s = SEASONAL_PERIOD.get(frequency, 12)

        # Seasonal ETS only with >= 2 full, continuous seasonal cycles.
        use_seasonal = len(arr) >= 2 * s

        # Try configs in order; a seasonal fit that fails (short segments are
        # version-sensitive in statsmodels) falls back to a non-seasonal
        # Holt fit rather than giving up. If a Holt-Winters fit *succeeds*
        # but the plausibility guard rejects its forecast, that rejection
        # is respected (no fallback around the guard) — see
        # test_ets_rejects_explosive_forecast.
        configs: List[Dict[str, Any]] = []
        if use_seasonal:
            configs.append({
                "trend": "add", "damped_trend": True,
                "seasonal": "add", "seasonal_periods": s,
            })
        configs.append({"trend": "add", "damped_trend": True, "seasonal": None})
        configs.append({"trend": None, "damped_trend": False, "seasonal": None})

        last_obs = float(arr[-1])
        saw_finite_forecast = False
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            for cfg in configs:
                try:
                    model = ExponentialSmoothing(arr, initialization_method="estimated", **cfg)
                    fit = model.fit(optimized=True)
                    val = float(fit.forecast(horizon)[-1])
                except Exception:
                    continue
                if math.isfinite(val):
                    saw_finite_forecast = True
                    if last_obs > 0 and (0.1 * last_obs <= val <= 5.0 * last_obs):
                        return max(0.0, val)
            if saw_finite_forecast:
                return None
            # Every Holt-Winters fit failed (dependency/optimizer issue):
            # deterministic SES fallback on the same calendar segment.
            level = _simple_exp_smoothing_forecast(arr)
            if level is not None and math.isfinite(level) and last_obs > 0 and (0.1 * last_obs <= level <= 5.0 * last_obs):
                return max(0.0, float(level))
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
        # Trailing gap-free segment of strictly positive prices (see ETS note
        # on calendar alignment); log transform requires positive values.
        tail = _trailing_contiguous_tail(series_df["modal_price"])
        arr = tail[tail > 0] if len(tail) else tail
        # ``tail[tail > 0]`` only drops values if a non-positive slipped into
        # the segment; validated series are > 0, so alignment is preserved.
        if len(arr) != len(tail):
            return None
        if len(arr) < self.min_observations:
            return None
        s = SEASONAL_PERIOD.get(frequency, 12)
        log_arr = np.log(arr.astype(float))
        last_obs = float(arr[-1])

        configs = [(False, False), (True, False)]
        if len(log_arr) >= 2 * s:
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
                # All Holt-Winters configs failed (dependency/optimizer
                # issue on this segment): log-space SES fallback, same
                # plausibility guard as the HW path below.
                level = _simple_exp_smoothing_forecast(log_arr)
                if level is None:
                    return None
                val = float(np.exp(level))
                if math.isfinite(val) and last_obs > 0 and (0.1 * last_obs <= val <= 5.0 * last_obs):
                    return max(0.0, val)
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
        # Trailing gap-free calendar segment only (see ETS note): a seasonal
        # ARIMA fit on NaN-compacted data would seasonally lag by array
        # position rather than by calendar period.
        arr = _trailing_contiguous_tail(series_df["modal_price"])
        if len(arr) < self.min_observations:
            return None

        s = SEASONAL_PERIOD.get(frequency, 12)
        use_seasonal = len(arr) >= (2 * s + 2)

        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            try:
                seasonal_order = (1, 0, 0, s) if use_seasonal else (0, 0, 0, 0)

                def _new_model() -> Any:
                    return SARIMAX(
                        arr,
                        order=(1, 1, 0),
                        seasonal_order=seasonal_order,
                        enforce_stationarity=False,
                        enforce_invertibility=False,
                    )

                # Attempt chain for a statsmodels/SciPy compatibility trap:
                # statsmodels <= 0.14 passes `disp` (explicitly, or its own
                # default True) into scipy.optimize.fmin_l_bfgs_b, which
                # removed that keyword in newer SciPy — every lbfgs fit then
                # raises TypeError and SARIMA silently returns None. Healthy
                # environments succeed on the first attempt (unchanged
                # lbfgs behaviour); broken ones fall through to Nelder-Mead,
                # which does not use that code path.
                fit = None
                last_error: Optional[Exception] = None
                for fit_kwargs in (
                    {"method": "lbfgs", "disp": False, "maxiter": 50},
                    {"method": "lbfgs", "maxiter": 50},
                    {"method": "nm", "disp": False, "maxiter": 200},
                    {"method": "nm", "maxiter": 200},
                ):
                    try:
                        with contextlib.redirect_stdout(io.StringIO()):
                            fit = _new_model().fit(**fit_kwargs)
                        break
                    except TypeError as exc:
                        last_error = exc
                        continue
                if fit is None:
                    raise last_error if last_error is not None else RuntimeError("SARIMA fit failed")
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
            elif col.startswith("rolling_std"):
                # Volatility must be scale-free like the other relative
                # features (previously rolling_std_6 leaked raw price level).
                rel[col] = vals / p0.where(p0 > 0)
            else:
                rel[col] = vals
        return rel

    def _fit_log_return_model(
        self,
        valid_train: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
    ) -> Optional[Dict[str, Any]]:
        """Train the deterministic log-return XGBoost once; shared by predict/explain."""
        # Frequency-specific feature set. ``origin_year`` (a tree cannot
        # extrapolate a future year and it encodes time memorisation) and the
        # constant per-horizon ``horizon`` column carry no signal here.
        candidate_cols = [
            c for c in feature_columns_for_frequency(frequency) + WEATHER_FEATURE_COLUMNS
            if c in valid_train.columns and c in origin_feature_row.index
            and c not in ("origin_year", "horizon")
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
        x_pred_df = (
            self._build_relative_features(origin_df, candidate_cols)
            .reindex(columns=X_train.columns)
            .fillna(train_medians)
        )

        y_log_ret = np.log(
            valid_train["target_price"].astype(float).to_numpy()
            / valid_train["price_lag_0"].astype(float).to_numpy()
        )

        model = XGBRegressor(
            n_estimators=80,
            max_depth=2,
            learning_rate=0.05,
            min_child_weight=5,
            reg_lambda=10.0,
            subsample=0.8,
            colsample_bytree=0.8,
            objective="reg:squarederror",
            # Pin the histogram method explicitly: it is the default in
            # XGBoost >= 3 but not in 2.x, and pinning it (with n_jobs=1
            # and a fixed seed) keeps fit/explain refits deterministic
            # across dependency versions.
            tree_method="hist",
            random_state=42,
            n_jobs=1,
        )
        model.fit(X_train.to_numpy(), y_log_ret)
        return {
            "model": model,
            "x_pred": x_pred_df,
            "feature_names": list(X_train.columns),
            "y_log_ret": y_log_ret,
        }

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

        origin_price = float(origin_p0)

        try:
            prepared = self._fit_log_return_model(valid_train, origin_feature_row, frequency)
            if prepared is None:
                return None
            pred_log_ret = float(prepared["model"].predict(prepared["x_pred"].to_numpy())[0])
            if not math.isfinite(pred_log_ret):
                return None
            # Bound extreme single-step log returns symmetrically (exp(-1)=0.37x .. exp(1)=2.72x).
            pred = origin_price * math.exp(max(-1.0, min(1.0, pred_log_ret)))
            if math.isfinite(pred):
                return max(0.0, pred)
        except Exception:
            return None
        return None


    def explain_prediction(
        self,
        series_df: pd.DataFrame,
        train_features_df: pd.DataFrame,
        origin_feature_row: pd.Series,
        frequency: str,
        horizon: int,
        top_n: int = 5,
    ) -> Dict[str, Any]:
        """Explain one log-return XGBoost prediction.

        Uses SHAP TreeExplainer when the optional ``shap`` package is
        installed. Without it, falls back to XGBoost gain importance and
        labels the output as such — gain shares are *not* SHAP values and
        are never presented as additive contributions. The fitted model is
        deterministic (fixed seed/hyperparameters), so the explained
        prediction matches :meth:`fit_predict` on identical inputs.
        """
        unavailable = {"status": "unavailable", "method": None, "prediction": None,
                       "top_positive": [], "top_negative": [], "top_features": []}
        if XGBRegressor is None or train_features_df is None or train_features_df.empty:
            return unavailable
        valid_train = train_features_df.dropna(subset=["target_price", "price_lag_0"]).copy()
        valid_train = valid_train[(valid_train["target_price"] > 0) & (valid_train["price_lag_0"] > 0)]
        origin_p0 = origin_feature_row.get("price_lag_0") if origin_feature_row is not None else None
        if len(valid_train) < self.min_observations or origin_p0 is None or pd.isna(origin_p0) or float(origin_p0) <= 0:
            return unavailable
        try:
            prepared = self._fit_log_return_model(valid_train, origin_feature_row, frequency)
            if prepared is None:
                return unavailable
            model = prepared["model"]
            x_pred = prepared["x_pred"]
            pred_log_ret = float(model.predict(x_pred.to_numpy())[0])
            if not math.isfinite(pred_log_ret):
                return unavailable
            clipped = max(-1.0, min(1.0, pred_log_ret))
            prediction = float(origin_p0) * math.exp(clipped)
            feature_names = prepared["feature_names"]
        except Exception:
            return unavailable

        try:
            import shap  # optional dependency; not in core requirements

            try:
                explainer = shap.TreeExplainer(model.get_booster())
            except Exception:
                explainer = shap.TreeExplainer(model)
            # The booster was trained on a plain numpy array (no feature
            # names); passing a named DataFrame makes some SHAP/XGBoost
            # version combinations raise a feature-name mismatch. A numpy
            # array is accepted by all supported combinations.
            shap_out = explainer(x_pred.to_numpy())
            values = np.asarray(shap_out.values, dtype=float).reshape(-1)
            if len(values) != len(feature_names):
                raise ValueError("Unexpected SHAP value shape")
            base_values = np.asarray(getattr(shap_out, "base_values", []), dtype=float).reshape(-1)
            contributions = [
                {"feature": name, "contribution_log_return": float(values[i])}
                for i, name in enumerate(feature_names)
            ]
            return {
                "status": "available",
                "method": "shap_tree_explainer",
                "prediction": prediction,
                "predicted_log_return": pred_log_ret,
                "base_value_log_return": float(base_values[0]) if len(base_values) else None,
                "top_positive": sorted([c for c in contributions if c["contribution_log_return"] > 0],
                                         key=lambda c: c["contribution_log_return"], reverse=True)[:top_n],
                "top_negative": sorted([c for c in contributions if c["contribution_log_return"] < 0],
                                         key=lambda c: c["contribution_log_return"])[:top_n],
                "top_features": [],
            }
        except Exception:
            pass

        # Fallback: normalised XGBoost gain importance (labelled, not SHAP).
        ranked = []
        try:
            scores = model.get_booster().get_score(importance_type="gain") or {}
            total = float(sum(scores.values())) or 1.0

            def _display_name(key: str) -> str:
                # Boosters trained on numpy arrays report keys like "f12";
                # map them back to the aligned feature names.
                if key.startswith("f") and key[1:].isdigit():
                    idx = int(key[1:])
                    if idx < len(feature_names):
                        return feature_names[idx]
                return key

            ranked = [
                {"feature": _display_name(name), "gain_share": float(val) / total}
                for name, val in sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
                if float(val) > 0
            ]
        except Exception:
            ranked = []
        if not ranked:
            # Booster score keys are opaque (f0, f1, ...); the sklearn API
            # exposes per-column gain importances aligned with feature_names.
            try:
                importances = np.asarray(model.feature_importances_, dtype=float)
                total = float(importances.sum()) or 1.0
                ranked = [
                    {"feature": feature_names[i], "gain_share": float(importances[i]) / total}
                    for i in np.argsort(importances)[::-1]
                    if i < len(feature_names) and importances[i] > 0
                ]
            except Exception:
                ranked = []
        return {
            "status": "available",
            "method": "xgboost_gain_importance_fallback",
            "prediction": prediction,
            "predicted_log_return": pred_log_ret,
            "base_value_log_return": None,
            "top_positive": [],
            "top_negative": [],
            "top_features": ranked[:top_n],
        }


class ValidatedEnsembleForecaster(BasePriceForecaster):
    """Median ensemble of Log-ETS, SARIMA, and log-return XGBoost.

    Composition is fixed: all three constituents must produce a prediction.
    Previously any two sufficed, so early folds silently used a different
    (two-model mean) ensemble than later folds, making fold metrics a mix of
    different forecasters.
    """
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
        if len(preds) < len(candidates):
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

