# Agry-Key Model Evaluation & Validation Specification (Phase 2)

## 1. Chronological Walk-Forward Validation
Random train-test splits are forbidden. For an ordered series of length $N$ and horizon $h$, expanding-window origins $k \in [T_{\min}, N - h - 1]$ evaluate only observed origins and observed targets ($P_k, P_{k+h} \neq \text{NaN}$):
- Series slice passed to statistical models: $t \le k$.
- Supervised pairs passed to ML models: `(target_date <= origin_date_k)`.
- Interval residuals used at fold $k$: strictly out-of-sample errors from folds $< k$.

## 2. Evaluation Metrics
- **MAE:** $\frac{1}{m}\sum |y_i - \hat{y}_i|$
- **RMSE:** $\sqrt{\frac{1}{m}\sum (y_i - \hat{y}_i)^2}$
- **Bias (ME):** $\frac{1}{m}\sum (\hat{y}_i - y_i)$
- **sMAPE:** $\frac{200}{m}\sum \frac{|y_i - \hat{y}_i|}{|y_i| + |\hat{y}_i|}$ (guarded for $0/0$)
- **Guarded MAPE:** Computed only over samples with $|y_i| \ge 1.0$; returns `None` when all actuals are zero or near-zero.
- **Directional Accuracy:** Percentage of folds where $\text{sign}(\hat{y}_{k+h} - P_k) = \text{sign}(y_{k+h} - P_k)$.
- **Interval Coverage:** Percentage of walk-forward actuals within $[L_k, U_k]$.

## 3. Validation Gate Policy
- Minimum $3$ evaluated walk-forward folds required.
- Complex models (`ets`, `sarima`, `xgboost`, `moving_average`) pass the gate only if `rmse <= 1.02 * baseline_rmse` and `mae <= 1.05 * baseline_mae` against the best baseline (`naive` or `seasonal_naive`). Otherwise `deployment_status = "REJECTED"`.

## 4. API Endpoints
- `GET /api/v1/models/status`
- `GET /api/v1/models/metrics`
- `GET /api/v1/models/predictions`
- `POST /api/v1/models/backtest` (Admin only; registers candidates without auto-promoting)
- `GET /api/v1/market/forecast` (Serves `PROMOTED` models or honest `unavailable`)

