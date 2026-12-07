# Agry-Key M6 — Independent Implementation Verification Audit

**Audit Date:** 2026-12-07  
**Branch:** `feature/phase2-hybrid-crop-allocation`  
**Mode:** Strictly Read-Only Verification (zero code edits, zero DB writes, zero migrations executed).

---

## Executive Summary Table

| Component | Code Implemented | Live Data Verified | Tests Passed | Production Ready |
| :--- | :---: | :---: | :---: | :---: |
| **Canonical DB Schema & Migration (`b1e2c3d4e5f6`)** | Yes | Yes (schema applied, 0 rows) | Yes | **Partial** (schema ready, data empty) |
| **Unified Ingestion Framework (`base_ingestor.py`)** | Yes | N/A (framework) | Yes (3 unit tests) | **Yes** |
| **Soil Intelligence (`soil_ingestor.py`)** | Yes | Yes (`SoilGrids` HTTP 200) | Yes (unit/API) | **No** (see Defect 1 & 2: total N conversion, `(0,0)` coord check) |
| **Weather Intelligence (`weather_ingestor.py`)** | Yes | Yes (`Open-Meteo` HTTP 200) | Yes (unit) | **Partial** (0 rows in DB; non-commercial Open-Meteo license) |
| **Market Intelligence (`market_ingestor.py`)** | Yes | Yes (`data.gov.in` HTTP 200) | Yes (Phase 2 tests) | **No** (0 rows in Supabase; `data.gov.in` is 1-day snapshot without arrivals) |
| **Govt Production & Yield (`production_ingestor.py`)** | Yes | No (0 rows in DB) | Yes (mocked CSV) | **No** (CSV import only; no live dataset loaded) |
| **Fuel & Logistics (`fuel_ingestor.py`, `cultivation_cost_service.py`)** | Yes | No (0 rows in DB) | Yes (mocked) | **No** (see Defect 3: per-trip cost scaled by `area_acres`) |
| **Feature Builder (`feature_builder.py`)** | Yes | N/A | Yes (synthetic) | **Yes** (strict `HISTORICAL_DAILY` & causal `<= origin_date` verified) |
| **Market Price Forecasting (`models.py`, `backtesting.py`)** | Yes | No (0 trained models) | Yes (synthetic) | **No** (strict gate fixed, but `INSUFFICIENT_DATA` in prod DB) |
| **Crop Yield Regression (`yield_forecaster.py`)** | Yes | No (0 rows) | Yes (synthetic) | **No** (see Defect 4: not wired into `YieldEstimationService`, no soil/weather features) |
| **API Endpoints (`data_quality`, `soil`, `models`)** | Yes | Yes (auth & schema checked) | Yes (3 API tests) | **Partial** (routes work; return `UNAVAILABLE`/`INSUFFICIENT_DATA` on empty DB) |
| **Flutter Integration (`decision_service.dart`, `crop_advisory_screen.dart`)** | Yes | No (widget tests only) | Yes (`129` passed) | **Partial** (provenance text added; `getDataQualityStatus`/`getResolvedSoilProvenance` not yet rendered in UI) |

---

## 1. Actual Database State (Active Supabase PostgreSQL)

Read-only SQL verification against `aws-1-ap-northeast-1.pooler.supabase.com`:
- **Current Alembic Revision:** `b1e2c3d4e5f6` (M6 migration is applied).
- **Row Counts Across All 17 M6 Tables:**
  - `soil_spatial_estimates`: **0**
  - `district_soil_surveys`: **0**
  - `farmer_soil_health_cards`: **0**
  - `weather_observations`: **0**
  - `historical_climate_data`: **0**
  - `market_price_trends`: **0**
  - `market_price_raw_records`: **0**
  - `district_crop_productions`: **0**
  - `fuel_price_index`: **0**
  - `transport_cost_index`: **0**
  - `cultivation_cost_records`: **0**
  - `crop_costs`: **0**
  - `forecast_model_versions`: **0**
  - `price_forecast_history`: **0**
  - `ingestion_runs`: **0**
  - `ingestion_checkpoints`: **0**
  - `data_quality_reports`: **0**
- **Coverage Metrics:** Earliest/latest observation dates = `None`; geographic coverage = `0` districts in DB; duplicate counts = `0`; historical records present = **False**.

---

## 2. External Ingestion Verification

| Source | Classification | Verified Findings |
| :--- | :--- | :--- |
| **`data.gov.in` AGMARKNET (`9ef84268-d588-465a-a308-a864a43d0070`)** | **LIVE_AND_VERIFIED** *(with scope limitation)* | Adapter & auth (`DATA_GOV_IN_API_KEY`) verified HTTP 200 JSON (`total=6160` on `2026-12-07`). **Only serves current-day snapshot**, no historical archive, no `arrival_quantity`, ~6,000 offset limit. |
| **Open-Meteo Archive & Forecast** | **LIVE_AND_VERIFIED** *(non-commercial license)* | HTTP 200 JSON verified. Chunked backfill (`backfill_district_history`) and forecast (`ingest_forecast_for_district`) implemented; commercial production requires paid Open-Meteo license. |
| **ISRIC SoilGrids v2.0** | **LIVE_AND_VERIFIED** | HTTP 200 JSON verified (`clay`, `nitrogen`, `phh2o`, `sand`, `soc`, `0-5cm`). Cached in `soil_spatial_estimates` by rounded lat/lon + depth. |
| **AGMARKNET Portal Historical Exports** | **CSV_IMPORT_ONLY** | `MarketIngestor.ingest_historical_csv` implemented; no automated portal scraper. |
| **DES Kerala / DESAGRI / UPAg Production Stats** | **CSV_IMPORT_ONLY** | `ProductionIngestor` implemented; no live API connected. |
| **PPAC Petrol & Diesel Prices** | **CSV_IMPORT_ONLY** | `FuelIngestor` implemented; `ppac.gov.in` is HTML-only with no verified JSON REST API. |
| **Soil Health Card Portal (`soilhealth.dac.gov.in`)** | **BLOCKED_BY_ACCESS_OR_LICENSING** | Portal requires login/institutional access; farmer SHCs rely on manual upload (`FarmerSoilHealthCard`). |
| **IMD Gridded/Station Bulk (`dsp.imdpune.gov.in`)** | **BLOCKED_BY_ACCESS_OR_LICENSING** | Requires DSP registration/approval. |

**Scheduling Status:** `DataIngestionScheduler` is implemented, but `ENABLE_BACKGROUND_SCHEDULER` is disabled by default; no automated ingestion runs have populated Supabase.

---

## 3. Soil Provenance & Spatial Accuracy

- **Separation Verified:** `FarmerSoilHealthCard` (`FARMER_PROVIDED`), `DistrictSoilSurvey` / `soil_survey.json` (`ESTIMATED`), and `SoilSpatialEstimate` (`ESTIMATED`, `250m`) are stored in separate tables and never overwrite each other.
- **Fallback Verified:** `SoilIngestor.resolve_soil_with_provenance` strictly checks SHC → District Survey/JSON → SoilGrids → `INSUFFICIENT_DATA`.
- **Defects Identified:**
  1. **Critical — Nitrogen Unit Conversion (`soil_ingestor.py:101`):** SoilGrids `nitrogen` is **Total N (`cg/kg`)**, not plant-available N (`kg/ha`). Multiplying by `0.2` produces a misleading `nitrogen_kg_per_hectare` value that is not comparable to ICAR SHC alkaline-KMnO4 available N.
  2. **Medium — Missing Coordinate Bounds Check (`soil_ingestor.py`):** `(0.0, 0.0)` or out-of-range lat/lon values are not rejected before querying/caching SoilGrids.

---

## 4. Weather & Market Feature Verification

- **Verified Leak-Free:**
  - `load_weather_series_for_district` strictly filters `WeatherObservation.observation_type == "HISTORICAL_DAILY"` (forecast rows `FORECAST_DAILY` are excluded).
  - `build_causal_features` computes 7/30/60/90-day rainfall, dry spells (`rainfall < 2.5mm`), `temp_anomaly_30d` (against `observation_date <= origin_date`), `et0_mean_30d`, `rain_et0_balance_30d`, and `soil_moisture_mean_14d` strictly using `observation_date <= origin_date`.
  - Market lags (`0, 1, 2, 3, 6, 12`), rolling means/stds, `price_spread_pct`, and `arrival_lag_0`/`arrival_mean_3` preserve `NaN` without forward/backward fill leakage; `XGBoostForecaster` imputes strictly from training-fold medians.

---

## 5. Prediction Algorithms Verification

- **Market Price Forecasting:** `naive`, `seasonal_naive`, `moving_average`, `ets`, `sarima`, `xgboost`, `ensemble` (`ValidatedEnsembleForecaster`). Promotion gate in `backtesting.py:221-223` now strictly requires `res.rmse < base_rmse * (1 - min_rmse_improvement)` and `res.mae <= base_mae`.
  - **Live DB Status:** `INSUFFICIENT_DATA` (`0` rows in `market_price_trends`, `0` rows in `forecast_model_versions`).
- **Crop Yield Prediction:** `YieldForecaster` (`ridge`, `random_forest`, `xgboost`) evaluated chronologically by `agricultural_year` against rolling-mean baseline.
  - **Live DB Status:** `INSUFFICIENT_DATA` (`0` rows in `district_crop_productions`).
  - **Defects Identified:**
    3. **Medium — `YieldForecaster` Not Wired & Missing Weather/Soil Features:** `YieldEstimationService` does not yet call `yield_forecaster`, and `YieldForecaster.load_yield_dataframe` encodes `season_code`/`district_code` on the full DataFrame before splitting and omits weather/soil predictors.

---

## 6. Financial Calculations Verification

- **No Double-Counting:** `financial_decision_service.py:583, 684` explicitly passes `mandi_distance_km=None` to `cultivation_cost_service.estimate_cost` and checks `transport_in_cultivation` before adding post-harvest freight.
- **Unavailable Fuel Behavior:** `calculate_transport_cost()` returns `status: "UNAVAILABLE"` with `None` fields (never silently `0`).
- **Critical Defect Identified:**
  4. **Critical — Trip Cost vs Per-Acre Scaling (`cultivation_cost_service.py:579-586`):** `calculate_transport_cost(distance_km=mandi_distance_km, diesel_rate_per_liter=..., quantity_quintals=quintals_per_acre)` computes `total_trip_cost_inr` for a **full round-trip**, and assigns `f_per_acre = Decimal(str(tc["total_trip_cost_inr"]))`. When `cultivation_cost_service` multiplies `f_per_acre * area_acres`, a 5-acre farm is charged **5 full round-trips** instead of scaling by vehicle load capacity (or `cost_per_quintal_inr * quintals_per_acre` based on truck capacity). Additionally, `financial_decision_service.py:702` still uses `FinancialCropOptimizer.calculate_freight_cost` rather than `FuelPriceIndex`.

---

## 7. API & Flutter Verification

- **Auth & Isolation:** `GET /api/v1/soil/resolve` enforces `Depends(get_current_user)` and derives `FarmerProfile` strictly from `current_user.id` (401 unauthenticated, 404 if no profile).
- **Schemas & Missing Data:** `GET /api/v1/data-quality/status` reports `UNAVAILABLE` with `total_records: 0`; `GET /api/v1/models/forecast` returns `status: "unavailable"`; `GET /api/v1/models/yield-evaluate` returns `status: "INSUFFICIENT_DATA"`.
- **Flutter:** `CropAdvisoryScreen` explicitly distinguishes laboratory SHC vs regional/spatial soil estimates; `DecisionService.getDataQualityStatus()` and `getResolvedSoilProvenance()` are implemented in the service layer (tested via backend API, not yet wired into a Flutter widget).

---

## 8. Migration Safety Verification

- **Target DB:** Supabase PostgreSQL (`aws-1-ap-northeast-1.pooler.supabase.com`), revision `b1e2c3d4e5f6` (`down_revision = 9f4c2e1b8a7d`).
- **Safety:** Non-destructive `upgrade()` (`soil_spatial_estimates`, `district_crop_productions`, 4 nullable/defaulted columns + 3 indexes on `fuel_price_index`), clean `downgrade()`, existing user/farm records intact.

---

## 9. Recommended Fixes (Prioritized)

1. **Fix `cultivation_cost_service.py:579-586` (Critical):** Compute freight per acre using a realistic vehicle load capacity (e.g. `15–20` quintals per mini-truck trip) rather than charging 1 full round-trip per acre, and wire `FuelPriceIndex` into `financial_decision_service.py` post-harvest freight.
2. **Fix `soil_ingestor.py:101` (Critical):** Remove the `* 0.2` Total-N-to-available-N conversion or store SoilGrids nitrogen as `total_nitrogen_cg_kg` / mark `nitrogen_kg_per_hectare = None` so it is never confused with ICAR SHC available N, and reject invalid `(0.0, 0.0)` coordinates.
3. **Execute Real Data Backfill:** Run `WeatherIngestor.backfill_district_history` for priority districts, import multi-year AGMARKNET CSVs (with arrivals), DES/UPAg production CSVs, and PPAC fuel CSVs into Supabase before running walk-forward backtests.
4. **Enhance `YieldForecaster`:** Move categorical encoding inside training folds, join causal seasonal weather + soil features, and wire gated `VALIDATED`/`PROMOTED` predictions into `YieldEstimationService`.
