# Agry-Key — Phase 5: Integrated Financial Decision Engine Report

**Date:** December 3, 2026  
**Branch:** `version-2-trial`  
**Alembic Revision:** `d2aca55c32fa (head)` (no new migrations created)  
**Test Suite Result:** `140 passed, 2 warnings in 12.10s` (`0 failed`, `0 skipped`)

---

## 1. Files Inspected (Audit)

- **Existing Financial & Phase 3/4 Services:**
  - [financial_crop_optimizer.py](file:///d:/Agry-key/backend/app/services/financial_crop_optimizer.py)
  - [agricultural_data_service.py](file:///d:/Agry-key/backend/app/services/agricultural_data_service.py)
  - [crop_suitability_service.py](file:///d:/Agry-key/backend/app/services/crop_suitability_service.py)
  - [yield_estimation_service.py](file:///d:/Agry-key/backend/app/services/yield_estimation_service.py)
  - [cultivation_cost_service.py](file:///d:/Agry-key/backend/app/services/cultivation_cost_service.py)
- **Existing Market & Forecasting Stack (Phase 2 / 2.5):**
  - [forecasting.py](file:///d:/Agry-key/backend/app/models/forecasting.py) (`ForecastModelVersion`, `PriceForecastHistory`)
  - [economics.py](file:///d:/Agry-key/backend/app/models/economics.py) (`MarketPriceTrend`, `CultivationCostRecord`, `CropCost`, `TransportCostIndex`)
  - [price_forecaster.py](file:///d:/Agry-key/backend/app/intelligence/forecasting/price_forecaster.py) (`MarketPriceForecasterService`)
  - [backtesting.py](file:///d:/Agry-key/backend/app/intelligence/evaluation/backtesting.py) (`walk_forward_backtest`)
  - [model_metrics.py](file:///d:/Agry-key/backend/app/intelligence/evaluation/model_metrics.py) (`compute_forecast_metrics`)
  - [market.py](file:///d:/Agry-key/backend/app/routers/market.py) & [models.py](file:///d:/Agry-key/backend/app/routers/models.py)

---

## 2. Files Created or Modified

### Created
- [financial_decision_service.py](file:///d:/Agry-key/backend/app/services/financial_decision_service.py) — Integrated Phase 5 decision service (`FinancialDecisionService`, `convert_tonnes_to_price_unit`, `reconcile_and_evaluate_forecasts`).
- [financial.py (schemas)](file:///d:/Agry-key/backend/app/schemas/financial.py) — Request/response Pydantic models (`CropComparisonRequest`, `CropComparisonResponse`, `CropFinancialEvaluationSchema`, `FinancialScenarioItem`, `SoilInfoInput`, `WaterWeatherInput`).
- [financial.py (router)](file:///d:/Agry-key/backend/app/routers/financial.py) — `POST /api/v1/financial/compare-crops` and `GET /api/v1/financial/forecast-evaluation`.
- [test_phase5_financial_decision_engine.py](file:///d:/Agry-key/backend/tests/test_phase5_financial_decision_engine.py) — 6 test suites covering all 17 verification requirements with clearly labeled synthetic fixtures.

### Modified
- [main.py](file:///d:/Agry-key/backend/app/main.py) — Mounted `financial.router` under `/api/v1`.

---

## 3. Existing Services Reused

- `crop_suitability_service.assess_all()` — 7-factor agro-climatic suitability scores & confidence.
- `yield_estimation_service.estimate_crop_yield()` — Baseline × adjustment `expected_yield_range` (`min`, `expected`, `max` in `tonnes/ha`) and `total_expected_production` (`tonnes`).
- `cultivation_cost_service.estimate_cost()` — 13-category `Decimal` cultivation cost breakdown with `FARMER_PROVIDED` precedence and SLTC/DES attribution.
- `FinancialCropOptimizer.calculate_freight_cost()` — Post-harvest freight rate (`₹0.35/Q/km + ₹30/Q`) invoked ONLY when `transportation` is not already included inside cultivation expenses.
- `price_forecaster_service.forecast_harvest_price()` — Checked first for validated/promoted price forecasts without inventing unvalidated predictions.
- `compute_forecast_metrics()` — Guarded MAE, RMSE, MAPE (`|y| >= 1.0`), sMAPE, directional accuracy, and interval coverage calculation.

Existing `financial_crop_optimizer.py` and `/api/v1/advisory/crop-recommendations` remain untouched.

---

## 4. Financial Formulas

All monetary computations use Python `Decimal` precision rounded to 2 decimal places (`ROUND_HALF_UP`):

- **Marketable Production:**
  $$\text{Marketable Production} = \text{Gross Production in Price Unit} \times \frac{\text{Marketable Yield \%}}{100}$$
  - Uses farmer-provided `marketable_yield_pct` (`FARMER_PROVIDED`) when entered; otherwise uses explicit crop-group defaults (`88%–95%`, `DOCUMENTED_ASSUMPTION`) exposed in `assumptions` and lowers overall confidence below `HIGH`. Never assumes `100%` silently.
- **Expected Revenue:**
  $$\text{Expected Revenue} = \text{Marketable Production} \times \text{Expected Selling Price}$$
- **Total Costs (Zero Freight Double-Counting):**
  $$\text{Total Costs} = \text{Cultivation Investment} + \text{Additional Selling Expenses}$$
  - If cultivation breakdown `transportation.status != "MISSING"`, `transport_included_in_cultivation = true` and `mandi_distance_km` freight is NOT added again into `additional_selling_expenses`.
- **Expected Net Profit, Per-Area Profit & ROI:**
  $$\text{Expected Net Profit} = \text{Expected Revenue} - \text{Total Costs}$$
  $$\text{Profit per Acre} = \frac{\text{Expected Net Profit}}{\text{Area (acres)}}, \quad \text{Profit per Hectare} = \frac{\text{Expected Net Profit}}{\text{Area (hectares)}}$$
  $$\text{ROI \%} = \begin{cases} \frac{\text{Expected Net Profit}}{\text{Cultivation Investment}} \times 100 & \text{if Cultivation Investment} > 0 \\ \text{null} & \text{otherwise} \end{cases}$$
- **Break-even Selling Price:**
  $$\text{Break-even Price} = \begin{cases} \frac{\text{Total Costs}}{\text{Marketable Production}} & \text{if Marketable Production} > 0 \\ \text{null} & \text{otherwise} \end{cases}$$

---

## 5. Unit-Conversion Rules

- **Production <-> Market Price Units (`convert_tonnes_to_price_unit`):**
  - `tonne` / `ton` / `metric ton` -> `tonnes × 1`
  - `quintal` / `qtl` / `100kg` -> `tonnes × 10`
  - `kg` / `kilogram` -> `tonnes × 1000`
  - Non-mass units (`piece`, `nos`, `bunch`, `dozen`, `liter`, `nut`) -> returns `None`, triggering explicit `status="unsupported_unit"` instead of corrupted conversion.
- **Area Conversions:** Exact `1 hectare = 2.4710538 acres` (`cultivation_cost_service.ACRES_PER_HECTARE`).

---

## 6. Data Sources and Provenance

- **Market Prices:** `MarketPriceTrend` (verified `VALID` rows excluding `demo_seed`), recording `price_source`, `market_name`, `commodity`, `observation_date`, `price_unit`, `historical_average_price` (when `>= 2` rows exist), and optional `FORECAST` metadata (`forecast_generation_date`, `target_date`, `model_version`).
- **Local Palakkad DB Snapshot (`agry_key.db`):** Holds 38 live AGMARKNET records (`2026-12-03`), covering **Banana** (`3` mandis, `5` rows), **Cassava / Tapioca** (`1` row), and **Ginger (Green)** (`1` row), plus 31 vegetable/other items; **0** rows for `Paddy`, `Coconut`, `Groundnut`.
- **Agronomic / Yield / Cost Sources:** Phase 3 (`KAU PoP`, `DES Kerala`, `ICAR SHC`, `IMD`, `CropCost`) and Phase 4 (`SLTC Kerala / NABARD Scale of Finance`, `CultivationCostRecord`, `CropCost`, `TransportCostIndex`, `FARMER_PROVIDED`).

---

## 7. Missing-Data Behavior

- **Missing Price / Missing Standardized Yield (e.g. `Coconut`) / Zero Itemized Cost Categories:** Never substituted with `₹0` profit or fabricated estimates; returns `status="incomplete_data"`, sets `expected_revenue_inr`, `expected_net_profit_inr`, and `break_even_price_per_unit` to `null`, lists missing items in `missing_information`, and places the crop in `incomplete_or_excluded_crops` (never falsely ranked as a financial winner).
- **Scenario Ranges (`Conservative` / `Expected` / `Optimistic`):** Generated strictly from validated forecast intervals OR `>= 3` distinct historical market observation dates combined with Phase 3 min/expected/max yield bounds. When `< 3` historical dates exist (e.g. current 1-day Palakkad snapshot), `scenarios_status = "insufficient_historical_data"` and `scenarios = null`.

---

## 8. Confidence Methodology

Overall confidence (`HIGH`, `MEDIUM`, `LOW`, `INSUFFICIENT`) follows a strict weakest-link rule across four dimensions:
1. Crop Suitability evidence coverage
2. Yield Estimation baseline sufficiency & observed factors
3. Cultivation Cost verified category count (`FARMER_PROVIDED` + `OFFICIAL_BENCHMARK`)
4. Market Price evidence depth (validated forecast / `>= 3` historical dates vs single-day quote vs unavailable) and marketable yield assumption (`FARMER_PROVIDED` vs `DOCUMENTED_ASSUMPTION`).

If status is not `"complete"`, confidence is `"INSUFFICIENT"`. In `compare_crops`, `HIGH`/`MEDIUM`-confidence options are prioritized over `LOW`-confidence profits in `recommended_option`, with explicit caution warnings when only `LOW`-confidence alternatives exist.

---

## 9. Forecast Validation Status

- Audited Phase 2 forecasting stack ([price_forecaster.py](file:///d:/Agry-key/backend/app/intelligence/forecasting/price_forecaster.py), [backtesting.py](file:///d:/Agry-key/backend/app/intelligence/evaluation/backtesting.py), [model_metrics.py](file:///d:/Agry-key/backend/app/intelligence/evaluation/model_metrics.py)).
- Verified `agry_key.db` currently has `0` `ForecastModelVersion` and `0` `PriceForecastHistory` rows because only 1 live market observation date (`2026-12-03`) has been ingested so far (`< 6` periods minimum for chronological walk-forward backtesting).
- Added causal reconciliation & out-of-sample evaluation (`reconcile_and_evaluate_forecasts` + `GET /api/v1/financial/forecast-evaluation`) enforcing `origin_date < target_date <= as_of_date` and requiring `>= 3` matured out-of-sample predictions before reporting `"evaluated"` (`sufficient_evidence = True`).

---

## 10. Test Results

- **Targeted Phase 5 tests (`.\backend\.venv\Scripts\pytest.exe backend/tests/test_phase5_financial_decision_engine.py`):** **6 passed, 2 warnings in 4.59s**.
- **Complete backend test suite (`.\backend\.venv\Scripts\pytest.exe backend/tests/`):** **140 passed, 2 warnings in 12.10s** (`0 failed`, `0 skipped`).
- **Alembic revision:** `d2aca55c32fa (head)`.
- **Restrictions verified:** Zero Flutter files modified, zero `.env` changes, zero production DB writes, `financial_crop_optimizer.py` preserved untouched.

---

## 11. Known Limitations

1. Local Palakkad `market_price_trends` currently covers only a single date (`2026-12-03`) and lacks `Paddy`, `Coconut`, and `Groundnut` entries; multi-date historical data is required before multi-horizon forecast models or empirical conservative/optimistic price scenarios activate automatically for Palakkad.
2. Itemized `cultivation_cost_records` and `crop_costs` tables hold `0` local rows until verified DES Kerala or farmer cost records are supplied, so financial comparison defaults to `incomplete_data` unless farmer costs are entered or `allow_scale_of_finance_estimates=True` is requested (`LOW` confidence).
3. Composite `Vegetables` yield (`10–25 t/ha`) spans multiple distinct mandi commodities (`Brinjal`, `Bhindi`, `Cucumber`, etc.); single-commodity vegetable mapping should be added before vegetable-specific profit comparisons.



## Decision API and allocation checks (#114, #115)

Each ranked crop in `POST /api/v1/decision/plan` exposes a `financial_summary`.
Read `price_source_type` independently from `forecast_status`. A latest quote
(`LATEST_OBSERVED`), historical observations (`OBSERVED_WITH_HISTORY`) and
`FARMER_PROVIDED` input do not establish a `VALIDATED_FORECAST`. Source and
freshness come from `price_source`, `price_observation_date` (forecast origin
for predictions), `price_target_date` and `price_is_stale`. A null date means
unknown. For forecast intervals, `price_lower_inr_per_tonne` and
`price_upper_inr_per_tonne` use the same units as `expected_price_inr_per_tonne`.
Missing or unconvertible bounds remain null. Check `yield_model_status` and
`yield_model_version` separately from `forecast_model_version`.

The same source, dates, price bounds and yield version accompany verified
alternatives in `POST /api/v1/decision/auto-recommend`, alongside `forecast_model`,
`evidence_coverage_pct`, and conservative and optimistic returns in INR.
Coverage is the share of weighted criteria supported by evidence. It is
not a probability. Inspect `stale_warnings` and `data_collection_status` even
when no alternatives pass the recommendation gates.

The allocation regression uses controlled model outputs for Palakkad paddy
at 0.5, 2 and 3 hectares. With 100% marketable yield, 5 t/ha times INR 25/kg
(or 2,500/quintal or 25,000/tonne) gives INR 125,000/ha per cycle. Subtracting
45,000 cultivation and 5,000 transport once leaves 75,000/ha. Scenario
returns span 30,000 to 130,000/ha. M4 includes three catalog cycles and
runs sensitivity analysis. Real projections apply the specified or disclosed
marketable percentage before pricing. These fixtures validate the arithmetic
and interfaces independently of model promotion and local data availability.

## Forecast outcome integrity addendum (2026-12-17)

- Forecast actuals now carry `actual_evaluation_version`. The `target_period_v1`
  evaluator recomputes outcomes from valid market evidence for the complete
  target period (calendar month, Monday–Sunday week, or exact day), and refuses
  to evaluate until that period is closed and the forecast was created before
  the period began. Repeated requests for one model/scope/origin/target period
  are treated as one comparison.
- The `b8a9c0d1e2f3` migration marks prior actuals `legacy_unverified`, clears
  cached observed counts/MAE so they cannot continue to influence live metrics,
  and enforces that a stored actual value and its evaluation-version marker are
  present together. The prediction-history endpoint withholds numeric legacy
  actuals and identifies them as unverified until recomputed from evidence.
- Current local validation: **500 backend tests passed, 4 skipped, 10 warnings**;
  the SQLite Alembic chain upgraded, passed `alembic check`, downgraded to base,
  and upgraded again. A migration regression also verifies legacy-label
  backfill, metric invalidation, the provenance constraint, and downgrade/
  re-upgrade behavior.
- These tests are not a PostgreSQL deployment run, Flutter test/build, staging
  acceptance, or production-data audit. Synthetic regression fixtures do not
  prove forecast accuracy or farmer outcomes; production decisions still
  require real, source-verified, chronologically held-out observations and
  monitored pilot results.
