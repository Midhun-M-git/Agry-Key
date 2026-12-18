"""Chronological expanding-window walk-forward backtesting and validation gate logic."""

from dataclasses import dataclass, field
import math
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

from app.intelligence.evaluation.model_metrics import compute_forecast_metrics
from app.intelligence.forecasting.models import MODEL_REGISTRY
from app.intelligence.processing.feature_builder import (
    FEATURE_COLUMNS_BASE,
    SEASONAL_PERIOD,
    WEATHER_FEATURE_COLUMNS,
    HistoricalSeriesBundle,
    build_causal_features,
)

MIN_WALK_FORWARD_FOLDS = 3


@dataclass
class ModelBacktestResult:
    model_name: str
    status: str  # "EVALUATED" | "INSUFFICIENT_DATA"
    backtest_folds: int = 0
    mae: Optional[float] = None
    rmse: Optional[float] = None
    mape: Optional[float] = None
    smape: Optional[float] = None
    bias: Optional[float] = None
    directional_accuracy: Optional[float] = None
    interval_coverage: Optional[float] = None
    residuals: List[float] = field(default_factory=list)  # y_actual - y_hat on walk-forward folds
    abs_residuals: List[float] = field(default_factory=list)
    passed_validation_gate: bool = False
    gate_notes: str = ""
    features_used: List[str] = field(default_factory=list)
    reason: Optional[str] = None


def _causal_interval_bounds(
    point_pred: float,
    prior_residuals: List[float],
    z_fallback: float = 1.28,
) -> Tuple[Optional[float], Optional[float]]:
    """
    Computes empirical out-of-sample conformal prediction interval strictly from prior fold residuals.
    Returns (None, None) until at least 3 out-of-sample residuals exist.
    """
    if len(prior_residuals) < 3:
        return None, None
    arr = np.asarray(prior_residuals, dtype=float)
    q_low = float(np.quantile(arr, 0.10))
    q_high = float(np.quantile(arr, 0.90))
    # Ensure non-degenerate symmetric minimum spread using MAD/std if quantiles collapse
    if (q_high - q_low) <= 0:
        spread = float(np.std(arr)) * z_fallback
        q_low, q_high = -spread, spread
    lower = max(0.0, round(point_pred + q_low, 2))
    upper = max(lower, round(point_pred + q_high, 2))
    return lower, upper


def walk_forward_backtest(
    bundle: HistoricalSeriesBundle,
    weather_df: Optional[pd.DataFrame] = None,
    horizon: int = 1,
    candidate_models: Optional[List[str]] = None,
    min_train_periods: Optional[int] = None,
    min_rmse_improvement: float = 0.0,
) -> Dict[str, Any]:
    """
    Runs chronological expanding-window walk-forward validation across baselines and candidate models.
    Never randomly shuffles observations and filters training sets by `target_date <= origin_date`.
    """
    series_df = bundle.series_df
    n = len(series_df)
    if bundle.observed_count < 6 or n <= horizon + MIN_WALK_FORWARD_FOLDS:
        return {
            "status": "unavailable",
            "reason": "Insufficient historical observations for chronological walk-forward validation.",
            "observed_count": bundle.observed_count,
            "total_periods": n,
            "horizon": horizon,
            "frequency": bundle.frequency,
            "results": {},
        }

    feat_df = build_causal_features(
        series_df=series_df,
        frequency=bundle.frequency,
        horizon=horizon,
        weather_df=weather_df,
    )

    model_names = candidate_models or ["naive", "seasonal_naive", "moving_average", "ets", "log_ets", "sarima", "xgboost"]
    start_k = min_train_periods if min_train_periods is not None else max(4, min(6, n // 3))
    max_k = n - horizon - 1
    if max_k < start_k:
        return {
            "status": "unavailable",
            "reason": "Series length too short for requested forecast horizon and validation folds.",
            "observed_count": bundle.observed_count,
            "total_periods": n,
            "horizon": horizon,
            "frequency": bundle.frequency,
            "results": {},
        }

    available_features = [c for c in FEATURE_COLUMNS_BASE + WEATHER_FEATURE_COLUMNS if c in feat_df.columns]
    results: Dict[str, ModelBacktestResult] = {}
    fold_keys: Dict[str, List[int]] = {}

    for m_name in model_names:
        forecaster = MODEL_REGISTRY.get(m_name)
        if forecaster is None:
            continue

        actuals: List[float] = []
        preds: List[float] = []
        origins: List[float] = []
        lowers: List[Optional[float]] = []
        uppers: List[Optional[float]] = []
        residuals: List[float] = []
        target_indices: List[int] = []
        fold_keys[m_name] = target_indices

        for k in range(start_k, max_k + 1):
            origin_price = series_df["modal_price"].iloc[k]
            actual_target = series_df["modal_price"].iloc[k + horizon]
            # Evaluate ONLY on real observed origins and real observed target outcomes
            if pd.isna(origin_price) or pd.isna(actual_target):
                continue

            origin_row = feat_df.iloc[k]
            origin_date = origin_row["origin_date"]

            # Strict causal slices: NO future prices in series_slice, NO future targets in train_feat_slice
            series_slice = series_df.iloc[: k + 1]
            train_feat_slice = feat_df[feat_df["target_date"] <= origin_date]

            pred = forecaster.fit_predict(
                series_df=series_slice,
                train_features_df=train_feat_slice,
                origin_feature_row=origin_row,
                frequency=bundle.frequency,
                horizon=horizon,
            )
            if pred is None or not math.isfinite(pred):
                continue

            # Later targets of overlapping multi-step folds are not known at this origin.
            matured = [err for idx, err in zip(target_indices, residuals) if idx <= k]
            lo, hi = _causal_interval_bounds(pred, matured)
            act_f = float(actual_target)

            actuals.append(act_f)
            preds.append(float(pred))
            origins.append(float(origin_price))
            lowers.append(lo)
            uppers.append(hi)
            residuals.append(act_f - float(pred))
            target_indices.append(k + horizon)

        if len(actuals) < MIN_WALK_FORWARD_FOLDS:
            results[m_name] = ModelBacktestResult(
                model_name=m_name,
                status="INSUFFICIENT_DATA",
                backtest_folds=len(actuals),
                reason=f"Fewer than {MIN_WALK_FORWARD_FOLDS} valid out-of-sample walk-forward folds evaluated ({len(actuals)}).",
                features_used=available_features if m_name == "xgboost" else ["modal_price"],
            )
            continue

        metrics = compute_forecast_metrics(
            actuals=actuals,
            predictions=preds,
            origins=origins,
            lowers=lowers,
            uppers=uppers,
        )
        results[m_name] = ModelBacktestResult(
            model_name=m_name,
            status="EVALUATED",
            backtest_folds=len(actuals),
            mae=metrics["mae"],
            rmse=metrics["rmse"],
            mape=metrics["mape"],
            smape=metrics["smape"],
            bias=metrics["bias"],
            directional_accuracy=metrics["directional_accuracy"],
            interval_coverage=metrics["interval_coverage"],
            residuals=residuals,
            abs_residuals=[abs(r) for r in residuals],
            features_used=available_features if m_name == "xgboost" else ["modal_price"],
        )

    # Compare against baseline (best of naive and seasonal_naive)
    baseline_candidates = [
        results[b]
        for b in ("naive", "seasonal_naive")
        if b in results and results[b].status == "EVALUATED" and results[b].rmse is not None
    ]
    if not baseline_candidates:
        return {
            "status": "unavailable",
            "reason": "Insufficient out-of-sample evaluation folds for baseline models.",
            "observed_count": bundle.observed_count,
            "total_periods": n,
            "horizon": horizon,
            "frequency": bundle.frequency,
            "results": {k: v.__dict__ for k, v in results.items()},
        }

    # Use widest baseline coverage first. Never reward skipped hard targets.
    best_baseline = min(baseline_candidates, key=lambda r: (-r.backtest_folds, r.rmse))
    base_rmse = best_baseline.rmse
    base_mae = best_baseline.mae

    for m_name, res in results.items():
        if res.status != "EVALUATED" or res.rmse is None or res.mae is None or base_rmse is None or base_mae is None:
            continue
        if fold_keys[m_name] != fold_keys[best_baseline.model_name]:
            res.gate_notes = "Rejected: evaluation targets differ from baseline."
            continue
        if m_name in ("naive", "seasonal_naive"):
            res.passed_validation_gate = (res.rmse <= base_rmse * 1.001)
            res.gate_notes = f"Baseline reference ({best_baseline.model_name} RMSE={base_rmse:.2f}, MAE={base_mae:.2f})."
        else:
            # Complex model passes gate ONLY if it strictly beats the best baseline
            max_allowed_rmse = base_rmse * (1.0 - max(0.0, float(min_rmse_improvement)))
            passes = (res.rmse < max_allowed_rmse) and (res.mae <= base_mae)
            res.passed_validation_gate = passes
            if passes:
                res.gate_notes = (
                    f"Passed strict baseline gate vs {best_baseline.model_name} "
                    f"(model RMSE={res.rmse:.2f} < threshold={max_allowed_rmse:.2f}, MAE={res.mae:.2f} <= {base_mae:.2f})."
                )
            else:
                res.gate_notes = (
                    f"Rejected by strict validation gate: did not beat {best_baseline.model_name} "
                    f"(model RMSE={res.rmse:.2f} vs threshold={max_allowed_rmse:.2f}, MAE={res.mae:.2f} vs {base_mae:.2f})."
                )

    evaluated_passing = [r for r in results.values() if r.passed_validation_gate and r.rmse is not None]
    best_model = min(evaluated_passing, key=lambda r: r.rmse) if evaluated_passing else best_baseline

    return {
        "status": "evaluated",
        "observed_count": bundle.observed_count,
        "total_periods": n,
        "horizon": horizon,
        "frequency": bundle.frequency,
        "best_baseline": best_baseline.model_name,
        "baseline_mae": base_mae,
        "baseline_rmse": base_rmse,
        "selected_model": best_model.model_name,
        "results": {k: v.__dict__ for k, v in results.items()},
    }

