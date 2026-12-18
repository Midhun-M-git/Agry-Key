# Agry-Key Market Price Forecasting Architecture (Phase 2)

## 1. What the Module Does
Estimates commodity harvest-date selling prices and empirical prediction intervals for a target `(commodity, district, market, frequency, horizon)` scope using validated historical price and causal weather series.

## 2. Why It Is Needed
Spot prices today do not represent harvest-time realizations 3–6 months later, and the legacy `dl_microservice` stub had no historical pipeline, baseline comparisons, or backtesting.

## 3. Input Data
- Evidence-grade rows from `market_price_trends` (see `processing/evidence.py::market_evidence`: `validation_status = VALID`, `observation_date <= today (IST)`, `modal_price > 0`, allow-listed `price_unit`, non-empty official source excluding demo/synthetic/benchmark-archive sources, strictly homogeneous `price_unit` per series).
- Causal historical weather observations from `weather_observations`, joined in windows ending at each origin period's **availability date** (period aggregates are knowable only at period end; see `available_date`/`target_available_date` in `feature_builder.py`).

## 4. Mathematical Formulation
For observed price $P_t$ at origin $t$ and horizon $h$ (e.g., $h=6$ months for 6-month harvest planning):
$$\hat{P}_{t+h} = f(P_t, P_{t-1}, \dots, X_t^{\text{causal}})$$

### Causal Feature Vector $X_t^{\text{causal}}$
- **Price lags:** $P_t, P_{t-1}, P_{t-2}, P_{t-3}, P_{t-6}, P_{t-12}$
- **Trailing rolling statistics (strictly over $[t-k+1, t]$):** $\bar{P}_{3}, \bar{P}_{6}, \bar{P}_{12}, \sigma_3, \sigma_6$
- **Market arrivals & spread:** `arrival_lag_0`, `arrival_mean_3`, `(max_price - min_price) / modal_price`
- **Deterministic harvest calendar features:** $\sin(2\pi m_{t+h}/12), \cos(2\pi m_{t+h}/12)$, Kerala seasonal code (Virippu/Mundakan/Puncha)
- **Causal weather (30d ending at $t$):** `weather_rain_sum_30d`, `weather_temp_mean_30d`, `weather_et0_mean_30d`

## 5. Models Compared
1. **Naive Baseline:** $\hat{P}_{t+h} = P_t$
2. **Seasonal Naive Baseline:** $\hat{P}_{t+h} = P_{t+h-ks}$ (strictly $\le t$)
3. **Moving Average Baseline:** $\hat{P}_{t+h} = \frac{1}{3}\sum_{i=0}^{2} P_{t-i}$
4. **ETS (`statsmodels.tsa.holtwinters.ExponentialSmoothing`):** Damped additive trend (+ additive seasonality when $\ge 2s$ periods observed).
5. **SARIMA (`statsmodels.tsa.statespace.SARIMAX`):** $(1,1,0) \times (1,0,0)_s$ when sufficient seasonal cycles exist.
6. **XGBoost (`xgboost.XGBRegressor`):** Direct horizon-$h$ log-return regression trained strictly on matured $(X_t, P_{t+h})$ pairs (`target_available_date <= available_date` of the origin), using frequency-specific relative features.
7. **Log-ETS:** Holt-Winters in log space with training-only AIC configuration selection.
8. **Ensemble:** Fixed-composition median of Log-ETS + SARIMA + XGBoost (all three required). It is promoted only if it strictly beats the best baseline **and every constituent** on the identical common evaluation window.

ETS/Log-ETS/SARIMA are fit on the trailing gap-free calendar segment only, so interior missing periods never shift the seasonal alignment.

## 6. Output Data & Uncertainty
- Returns `expected_price`, `[lower_prediction_bound, upper_prediction_bound]` (80% empirical out-of-sample residual quantiles), `harvest_date`, `model_name`, `model_version`, `validation_mae`, `validation_rmse`, `directional_accuracy`, `interval_coverage`, and `data_quality` (`ESTIMATED` or `UNAVAILABLE`).
- Explicit disclaimer: *"Prediction interval — not a guaranteed minimum or maximum selling price."*

## 7. Validation Gates & Production Safety
- Newly evaluated models are stored as `VALIDATED` or `REJECTED` in `forecast_model_versions`—never auto-promoted.
- Promotion additionally requires a training-dataset hash (covering modal/min/max prices and arrivals, plus weather inputs for XGBoost/ensemble), at least 6 walk-forward folds and at least 24 observations; serving rejects artifacts whose hash no longer matches the current data.
- `GET /api/v1/market/forecast` serves predictions **only** when a model has been explicitly `PROMOTED`; otherwise returns `status: "unavailable"` and `dl_forecasting_client.py` remains fail-closed. XGBoost responses include an `explanation` field (SHAP TreeExplainer values when the optional `shap` package is installed, otherwise labelled XGBoost gain-importance fallback — never presented as SHAP).

## 8. Limitations
- Multi-horizon forecasting accuracy cannot be proven until sufficient multi-month/multi-year AGMARKNET history is ingested into the database.
- Missing calendar periods remain `NaN` rather than fabricated; sparse series cannot support seasonal SARIMA/ETS and fail closed.

