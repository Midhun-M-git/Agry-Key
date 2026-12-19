"""Forecast accuracy, bias, directional accuracy, and uncertainty interval metrics."""

import math
from typing import Dict, List, Optional, Sequence
import numpy as np


def compute_forecast_metrics(
    actuals: Sequence[float],
    predictions: Sequence[float],
    origins: Optional[Sequence[Optional[float]]] = None,
    lowers: Optional[Sequence[Optional[float]]] = None,
    uppers: Optional[Sequence[Optional[float]]] = None,
    mape_epsilon: float = 1.0,
) -> Dict[str, Optional[float]]:
    """
    Computes MAE, RMSE, sMAPE, guarded MAPE, Bias, Directional Accuracy, and Interval Coverage.
    Handles zero and near-zero actuals cleanly without division-by-zero or infinite MAPE.
    """
    if len(actuals) == 0 or len(actuals) != len(predictions):
        return {
            "mae": None,
            "rmse": None,
            "mape": None,
            "smape": None,
            "bias": None,
            "directional_accuracy": None,
            "interval_coverage": None,
            "mean_interval_width": None,
            "winkler_score": None,
        }

    y = np.asarray(actuals, dtype=float)
    y_hat = np.asarray(predictions, dtype=float)
    errors = y_hat - y
    abs_errors = np.abs(errors)

    mae = float(np.mean(abs_errors))
    rmse = float(np.sqrt(np.mean(errors ** 2)))
    bias = float(np.mean(errors))

    # Guarded MAPE: ignore zero or near-zero actuals (|y| < mape_epsilon)
    valid_mape_mask = np.abs(y) >= mape_epsilon
    if np.any(valid_mape_mask):
        mape = float(np.mean(abs_errors[valid_mape_mask] / np.abs(y[valid_mape_mask])) * 100.0)
    else:
        mape = None

    # Symmetric MAPE: 200 * |y - y_hat| / (|y| + |y_hat|); 0 if both are 0
    denom = np.abs(y) + np.abs(y_hat)
    smape_terms = np.divide(
        200.0 * abs_errors,
        denom,
        out=np.zeros_like(denom, dtype=float),
        where=denom > 0,
    )
    smape = float(np.mean(smape_terms))

    # Directional accuracy vs origin P_t
    dir_acc: Optional[float] = None
    if origins is not None and len(origins) == len(actuals):
        dir_hits = []
        for act, pred, orig in zip(y, y_hat, origins):
            if orig is None or math.isnan(orig):
                continue
            actual_diff = act - orig
            pred_diff = pred - orig
            if actual_diff == 0 and pred_diff == 0:
                dir_hits.append(1.0)
            elif actual_diff * pred_diff > 0:
                dir_hits.append(1.0)
            else:
                dir_hits.append(0.0)
        if dir_hits:
            dir_acc = float(np.mean(dir_hits) * 100.0)

    # Empirical prediction interval coverage, mean width, and Winkler score (alpha=0.20 for 80% intervals).
    # Coverage alone can be gamed by arbitrarily wide intervals; width/Winkler make sharpness visible.
    coverage: Optional[float] = None
    mean_interval_width: Optional[float] = None
    winkler_score: Optional[float] = None
    if lowers is not None and uppers is not None and len(lowers) == len(actuals):
        cov_hits = []
        widths = []
        winkler_terms = []
        alpha = 0.20
        for act, lo, hi in zip(y, lowers, uppers):
            if lo is None or hi is None or math.isnan(lo) or math.isnan(hi):
                continue
            cov_hits.append(1.0 if (lo <= act <= hi) else 0.0)
            width = float(hi) - float(lo)
            widths.append(width)
            if act < lo:
                winkler_terms.append(width + (2.0 / alpha) * (float(lo) - float(act)))
            elif act > hi:
                winkler_terms.append(width + (2.0 / alpha) * (float(act) - float(hi)))
            else:
                winkler_terms.append(width)
        if cov_hits:
            coverage = float(np.mean(cov_hits) * 100.0)
            mean_interval_width = float(np.mean(widths))
            winkler_score = float(np.mean(winkler_terms))

    return {
        "mae": round(mae, 4),
        "rmse": round(rmse, 4),
        "mape": round(mape, 4) if mape is not None else None,
        "smape": round(smape, 4),
        "bias": round(bias, 4),
        "directional_accuracy": round(dir_acc, 2) if dir_acc is not None else None,
        "interval_coverage": round(coverage, 2) if coverage is not None else None,
        "mean_interval_width": round(mean_interval_width, 4) if mean_interval_width is not None else None,
        "winkler_score": round(winkler_score, 4) if winkler_score is not None else None,
    }
