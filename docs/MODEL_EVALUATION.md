# Agry-Key Model Evaluation & Validation Specification (Phase 2)

## 1. Chronological Walk-Forward Validation
Random train-test splits are forbidden. For an ordered series of length $N$ and horizon $h$, expanding-window origins $k \in [T_{\min}, N - h - 1]$ evaluate only observed origins and observed targets ($P_k, P_{k+h} \neq \text{NaN}$):
- Series slice passed to statistical models: $t \le k$.
- Supervised pairs passed to ML models: only rows whose target period is *available* at the origin (`target_available_date <= available_date_k`). A period aggregate is available at the end of its period, not at its period-start label.
- Interval residuals used at fold $k$: strictly out-of-sample errors from folds $< k$.
- **Identical evaluation windows:** every candidate that can predict is scored on the *same* set of forecast origins (the intersection of their predictable origins). Models are never compared on private origin subsets. The common origin count and dates are stored with each evaluation.

## 2. Evaluation Metrics
- **MAE:** $\frac{1}{m}\sum |y_i - \hat{y}_i|$
- **RMSE:** $\sqrt{\frac{1}{m}\sum (y_i - \hat{y}_i)^2}$
- **Bias (ME):** $\frac{1}{m}\sum (\hat{y}_i - y_i)$
- **sMAPE:** $\frac{200}{m}\sum \frac{|y_i - \hat{y}_i|}{|y_i| + |\hat{y}_i|}$ (guarded for $0/0$)
- **Guarded MAPE:** Computed only over samples with $|y_i| \ge 1.0$; returns `None` when all actuals are zero or near-zero.
- **Directional Accuracy:** Percentage of folds where $\text{sign}(\hat{y}_{k+h} - P_k) = \text{sign}(y_{k+h} - P_k)$.
- **Interval Coverage:** Percentage of walk-forward actuals within $[L_k, U_k]$.
- **Mean Interval Width / Winkler Score (80%):** Sharpness-penalised interval quality; coverage alone is not sufficient evidence of calibrated uncertainty.

## 3. Validation Gate Policy
- Minimum $3$ evaluated walk-forward folds on the common window required to report a model as `EVALUATED` (otherwise `INSUFFICIENT_DATA`).
- Complex models (`ets`, `log_ets`, `sarima`, `xgboost`, `moving_average`, `ensemble`) pass the gate only if `rmse < baseline_rmse` (strictly, after the configurable minimum improvement) and `mae <= baseline_mae` against the best baseline (`naive` or `seasonal_naive` on RMSE, same common window). Otherwise `deployment_status = "REJECTED"`.
- The `ensemble` additionally passes only if it strictly beats **every** constituent (`log_ets`, `sarima`, `xgboost`: RMSE lower, MAE no worse) on the common window, with all constituents evaluated.
- **Promotion floors** (enforced in `promote_model_version`, not only in callers): dataset hash present, at least $6$ walk-forward folds, at least $24$ training observations, and (for non-baselines) RMSE strictly below and MAE no worse than the stored baseline. Serving rejects artifacts whose training-dataset hash (all price/arrival inputs, plus weather for XGBoost/ensemble) no longer matches the current data.

## 4. API Endpoints
- `GET /api/v1/models/status`
- `GET /api/v1/models/metrics`
- `GET /api/v1/models/predictions`
- `POST /api/v1/models/backtest` (Admin only; registers candidates without auto-promoting)
- `GET /api/v1/market/forecast` (Serves `PROMOTED` models or honest `unavailable`)

