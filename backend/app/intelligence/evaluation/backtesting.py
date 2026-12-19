"""Chronological expanding-window walk-forward backtesting and validation gate logic."""

from dataclasses import dataclass, field
import math
from typing import Any, Dict, List, Optional, Tuple
import numpy as np
import pandas as pd

from app.intelligence.evaluation.model_metrics import compute_forecast_metrics
from app.intelligence.forecasting.models import MODEL_REGISTRY
from app.intelligence.processing.evidence import today_ist
from app.intelligence.processing.feature_builder import (
    SEASONAL_PERIOD,
    WEATHER_FEATURE_COLUMNS,
    HistoricalSeriesBundle,
    build_causal_features,
    feature_columns_for_frequency,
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
    mean_interval_width: Optional[float] = None
    winkler_score: Optional[float] = None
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

    available_features = [
        c for c in feature_columns_for_frequency(bundle.frequency) + WEATHER_FEATURE_COLUMNS
        if c in feat_df.columns
    ]

    def _features_used_for(name: str) -> List[str]:
        # XGBoost consumes the engineered feature set; the ensemble does too
        # via its XGBoost constituent. All other candidates are univariate
        # (modal price only). (Previously the ensemble was mis-reported as
        # univariate.) origin_year/horizon are excluded to match the columns
        # XGBoostForecaster actually fits on.
        if name in ("xgboost", "ensemble"):
            return [c for c in available_features if c not in ("origin_year", "horizon")]
        return ["modal_price"]

    # Candidate origins: ONLY real observed origins with a real observed
    # target outcome. Every model is scored on this same origin universe.
    origins_info: List[Dict[str, Any]] = []
    as_of = today_ist()
    for k in range(start_k, max_k + 1):
        origin_price = series_df["modal_price"].iloc[k]
        actual_target = series_df["modal_price"].iloc[k + horizon]
        if pd.isna(origin_price) or pd.isna(actual_target):
            continue
        origin_row = feat_df.iloc[k]
        # An open week's or month's running average is not its final outcome.
        if "target_available_date" in feat_df.columns and origin_row["target_available_date"] > as_of:
            continue
        origins_info.append({
            "k": k,
            "origin_price": float(origin_price),
            "actual_target": float(actual_target),
            "origin_row": origin_row,
            "origin_date": origin_row["origin_date"],
            "available_date": origin_row["available_date"] if "available_date" in feat_df.columns else origin_row["origin_date"],
        })
    info_by_k = {info["k"]: info for info in origins_info}
    has_availability = "target_available_date" in feat_df.columns and "available_date" in feat_df.columns

    # Pass 1: collect point predictions per model per origin. Fitting is
    # unchanged (strict causal slices); only the *scoring* is unified below.
    preds_by_model: Dict[str, Dict[int, float]] = {}
    resolved_model_names: List[str] = []
    for m_name in model_names:
        forecaster = MODEL_REGISTRY.get(m_name)
        if forecaster is None:
            continue
        resolved_model_names.append(m_name)
        model_preds: Dict[int, float] = {}
        for info in origins_info:
            k = info["k"]
            # Strict causal slices: NO future prices in series_slice; training
            # rows only once their target period is available at this origin.
            series_slice = series_df.iloc[: k + 1]
            if has_availability:
                train_feat_slice = feat_df[feat_df["target_available_date"] <= info["available_date"]]
            else:
                train_feat_slice = feat_df[feat_df["target_date"] <= info["origin_date"]]
            pred = forecaster.fit_predict(
                series_df=series_slice,
                train_features_df=train_feat_slice,
                origin_feature_row=info["origin_row"],
                frequency=bundle.frequency,
                horizon=horizon,
            )
            if pred is None or not math.isfinite(pred):
                continue
            model_preds[k] = float(pred)
        preds_by_model[m_name] = model_preds

    # H1: identical evaluation windows. Models with at least the minimum
    # number of predictions are "eligible"; every eligible model is then
    # scored on the intersection of their origin sets — never on its own
    # private subset (which biased comparisons toward late-starting models).
    eligible_models = {
        name: preds for name, preds in preds_by_model.items()
        if len(preds) >= MIN_WALK_FORWARD_FOLDS
    }
    if eligible_models:
        common_key_set = set.intersection(*[set(preds.keys()) for preds in eligible_models.values()])
    else:
        common_key_set = set()
    common_keys = sorted(common_key_set)

    results: Dict[str, ModelBacktestResult] = {}
    for m_name in resolved_model_names:
        if m_name in eligible_models:
            continue
        n_preds = len(preds_by_model.get(m_name, {}))
        results[m_name] = ModelBacktestResult(
            model_name=m_name,
            status="INSUFFICIENT_DATA",
            backtest_folds=n_preds,
            reason=f"Fewer than {MIN_WALK_FORWARD_FOLDS} valid out-of-sample walk-forward folds evaluated ({n_preds}).",
            features_used=_features_used_for(m_name),
        )

    for m_name, model_preds in eligible_models.items():
        if len(common_keys) < MIN_WALK_FORWARD_FOLDS:
            results[m_name] = ModelBacktestResult(
                model_name=m_name,
                status="INSUFFICIENT_DATA",
                backtest_folds=len(common_keys),
                reason=(
                    f"Only {len(common_keys)} forecast origins are common to all evaluated models; "
                    f"at least {MIN_WALK_FORWARD_FOLDS} identical-window folds are required."
                ),
                features_used=_features_used_for(m_name),
            )
            continue

        actuals: List[float] = []
        preds: List[float] = []
        origins: List[float] = []
        lowers: List[Optional[float]] = []
        uppers: List[Optional[float]] = []
        residuals: List[float] = []
        prior_targets: List[Tuple[int, float]] = []

        for k in common_keys:
            info = info_by_k[k]
            pred = model_preds[k]
            # Later targets of overlapping multi-step folds are not known at this origin.
            matured = [err for idx, err in prior_targets if idx <= k]
            lo, hi = _causal_interval_bounds(pred, matured)
            act_f = info["actual_target"]

            actuals.append(act_f)
            preds.append(float(pred))
            origins.append(info["origin_price"])
            lowers.append(lo)
            uppers.append(hi)
            residuals.append(act_f - float(pred))
            prior_targets.append((k + horizon, residuals[-1]))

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
            backtest_folds=len(common_keys),
            mae=metrics["mae"],
            rmse=metrics["rmse"],
            mape=metrics["mape"],
            smape=metrics["smape"],
            bias=metrics["bias"],
            directional_accuracy=metrics["directional_accuracy"],
            interval_coverage=metrics["interval_coverage"],
            mean_interval_width=metrics.get("mean_interval_width"),
            winkler_score=metrics.get("winkler_score"),
            residuals=residuals,
            abs_residuals=[abs(r) for r in residuals],
            features_used=_features_used_for(m_name),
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
            "common_evaluation_origins": len(common_keys),
            "common_origin_dates": [info_by_k[k]["origin_date"].isoformat() for k in common_keys],
            "results": {k: v.__dict__ for k, v in results.items()},
        }

    best_baseline = min(baseline_candidates, key=lambda r: r.rmse if r.rmse is not None else float("inf"))
    base_rmse = best_baseline.rmse
    base_mae = best_baseline.mae

    for m_name, res in results.items():
        if res.status != "EVALUATED" or res.rmse is None or res.mae is None or base_rmse is None or base_mae is None:
            continue
        if m_name in ("naive", "seasonal_naive"):
            res.passed_validation_gate = (res.rmse <= base_rmse * 1.001)
            res.gate_notes = f"Baseline reference ({best_baseline.model_name} RMSE={base_rmse:.2f}, MAE={base_mae:.2f})."
        else:
            # Complex model passes gate ONLY if it strictly beats the best baseline
            max_allowed_rmse = base_rmse * (1.0 - max(0.0, float(min_rmse_improvement)))
            passes = (res.rmse < max_allowed_rmse) and (res.mae <= base_mae)
            constituent_note = ""
            if m_name == "ensemble":
                # M1 / repo M6.1 policy: an ensemble may pass only if it
                # strictly beats *every* constituent on the same common
                # window (RMSE strictly lower, MAE no worse), and all
                # constituents must themselves have been evaluated.
                constituent_names = ["log_ets", "sarima", "xgboost"]
                evaluated_constituents = [
                    results[c] for c in constituent_names
                    if c in results and results[c].status == "EVALUATED"
                    and results[c].rmse is not None and results[c].mae is not None
                ]
                if len(evaluated_constituents) < len(constituent_names):
                    missing = [c for c in constituent_names if c not in {r.model_name for r in evaluated_constituents}]
                    passes = False
                    constituent_note = (
                        f" Ensemble rejected: constituent(s) {', '.join(missing)} were not evaluated "
                        f"on the common window, so ensemble-vs-constituent comparison is unavailable."
                    )
                elif not all(res.rmse < c.rmse and res.mae <= c.mae for c in evaluated_constituents):
                    passes = False
                    constituent_note = (
                        " Ensemble rejected: it must strictly beat every constituent "
                        "(RMSE < each constituent, MAE <= each constituent) on the common window; "
                        + ", ".join(f"{c.model_name} RMSE={c.rmse:.2f} MAE={c.mae:.2f}" for c in evaluated_constituents)
                        + f" vs ensemble RMSE={res.rmse:.2f} MAE={res.mae:.2f}."
                    )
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
                    + constituent_note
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
        "common_evaluation_origins": len(common_keys),
        "common_origin_dates": [info_by_k[k]["origin_date"].isoformat() for k in common_keys],
        "results": {k: v.__dict__ for k, v in results.items()},
    }

