# M6 — Unified Agricultural Data Intelligence Implementation Report

**Branch:** `feature/phase2-hybrid-crop-allocation`  
**Implementation Date:** 2026-12-07  
**Status Summary (Honest Distinction):**
- **Implemented Code:** M6.2–M6.5 unified ingestion, canonical models/migration, causal feature store, market & yield forecasting engines, fuel-indexed logistics, API routes, Flutter provenance UI, and scheduler/monitoring.
- **Database Migration:** Applied `b1e2c3d4e5f6` (`9f4c2e1b8a7d -> b1e2c3d4e5f6`) cleanly to Supabase PostgreSQL.
- **Passing Automated Tests:** Backend `pytest` (`246 passed`, including 9 new M6 tests) and Flutter `flutter test --no-pub` (`129 passed`).
- **Live API Access Verified:** `data.gov.in` AGMARKNET (`9ef84268-d588-465a-a308-a864a43d0070`), Open-Meteo Archive & Forecast, and ISRIC SoilGrids v2.0 all returned HTTP 200 JSON in M6.1 probes.
- **Trained & Deployed Models in Production:** `0` promoted models in live Supabase PostgreSQL (awaiting multi-year historical market/production dataset backfill).

---

## 1. Architecture Implemented

```text
External Sources (data.gov.in, Open-Meteo, SoilGrids v2.0, DES/UPAg CSV, PPAC CSV)
    ↓
Source-Specific Adapters (BaseSourceAdapter + SourceAdapterMetadata)
    ↓
Unified Ingestion Framework (base_ingestor.py: bounded retry, SHA-256 dedupe, IngestionRun, DataQualityReport)
    ↓
Normalization & Validation (normalizer.py, validator.py)
    ↓
Canonical Agricultural Database (PostgreSQL / Alembic rev b1e2c3d4e5f6)
    ↓
Causal Feature Engineering (feature_builder.py: 7/30/60/90d weather, dry spells, ET0 balance, lags, spreads)
    ↓
Two Separate Prediction Systems:
  1. Market Price Forecaster (models.py, price_forecaster.py, backtesting.py)
  2. Supervised Yield Forecaster (yield_forecaster.py, yield_estimation_service.py baseline fallback)
    ↓
Fuel-Indexed Logistics & Financial Decision Engine (cultivation_cost_service.py, financial_decision_service.py)
    ↓
FastAPI Endpoints & Flutter Application (CropAdvisoryScreen provenance + DecisionService)
```

---

## 2. Existing Code Reused

- `AgmarknetFetcher`, `MarketIngestor`, `WeatherIngestor`, `CostIngestor`, `DataIngestionScheduler`.
- `normalizer.py`, `validator.py`, `feature_builder.py`, `model_metrics.py`, `backtesting.py`, `price_forecaster.py`.
- `AgriculturalDataService`, `CropSuitabilityService`, `YieldEstimationService`, `CultivationCostService`, `FinancialDecisionService`.
- Existing Flutter `ApiService`, `DecisionService`, `SavedFarmProfileNotifier`, and `CropAdvisoryScreen`.

---

## 3. New & Modified Files

### New Files
- `backend/alembic/versions/b1e2c3d4e5f6_m6_agricultural_intelligence_tables.py`
- `backend/app/intelligence/ingestion/base_ingestor.py`
- `backend/app/intelligence/ingestion/soil_ingestor.py`
- `backend/app/intelligence/ingestion/production_ingestor.py`
- `backend/app/intelligence/ingestion/fuel_ingestor.py`
- `backend/app/intelligence/forecasting/yield_forecaster.py`
- `backend/tests/test_m6_ingestion_pipeline.py`
- `backend/tests/test_m6_prediction_engine.py`
- `backend/tests/test_m6_api_and_integration.py`
- `docs/M6_1_AGRICULTURAL_DATA_READINESS_AUDIT.md`
- `docs/M6_AGRICULTURAL_DATA_INTELLIGENCE_IMPLEMENTATION.md`

### Modified Files
- `backend/app/models/soil.py` (`SoilSpatialEstimate`)
- `backend/app/models/economics.py` (`DistrictCropProduction`, `FuelPriceIndex` provenance columns)
- `backend/app/models/__init__.py`
- `backend/app/intelligence/ingestion/dataset_adapters.py`
- `backend/app/intelligence/ingestion/weather_ingestor.py` (chunked `backfill_district_history`, `ingest_forecast_for_district`)
- `backend/app/intelligence/ingestion/market_ingestor.py` (`ingest_historical_csv`)
- `backend/app/intelligence/ingestion/scheduler.py` (`run_forecast_weather_job`, `run_soil_spatial_job`, `check_freshness_and_drift`)
- `backend/app/intelligence/processing/feature_builder.py` (7/30/60/90d weather windows, `HISTORICAL_DAILY` filter, ET0 balance, soil moisture)
- `backend/app/intelligence/forecasting/models.py` (`ValidatedEnsembleForecaster`)
- `backend/app/intelligence/evaluation/backtesting.py` (strict baseline-beating promotion gate)
- `backend/app/services/cultivation_cost_service.py` (fuel-indexed transport cost via `FuelPriceIndex`)
- `backend/app/routers/data_quality.py` (expanded dataset coverage reporting)
- `backend/app/routers/soil.py` (`GET /api/v1/soil/resolve`)
- `backend/app/routers/models.py` (`GET /api/v1/models/forecast`, `GET /api/v1/models/yield-evaluate`)
- `Frontend/lib/services/decision_service.dart` (`getDataQualityStatus`, `getResolvedSoilProvenance`)
- `Frontend/lib/screens/crop_advisory_screen.dart` (explicit estimated vs laboratory soil source notice)

---

## 4. Database Migrations

- **Revision:** `b1e2c3d4e5f6` (revises `9f4c2e1b8a7d`), applied to Supabase PostgreSQL via `alembic upgrade head`.
- **Additions (non-destructive):**
  - `soil_spatial_estimates` table with unique `dedupe_key` and `(latitude, longitude, depth_cm)` index.
  - `district_crop_productions` table with unique `dedupe_key` and `(crop_name, district, agricultural_year)` index.
  - `fuel_price_index` new nullable/defaulted columns: `effective_date`, `source_record_id`, `data_quality`, `dedupe_key`.

---

## 5. External Data Sources, Licensing & Coverage Reality

- **`data.gov.in` AGMARKNET (`9ef84268-d588-465a-a308-a864a43d0070`):** GODL India; HTTP 200 JSON verified, **rolling current-day snapshot only** (`total=6160` on `2026-12-07`), lacks `arrival_quantity`. Historical multi-year market backfill requires AGMARKNET portal CSV exports via `MarketIngestor.ingest_historical_csv`.
- **Open-Meteo Archive & Forecast:** CC BY 4.0 non-commercial (commercial prod requires paid plan); HTTP 200 JSON verified; `WeatherIngestor.backfill_district_history` supports chunked multi-year history, strictly separated from `FORECAST_DAILY`.
- **ISRIC SoilGrids v2.0:** CC BY 4.0; HTTP 200 JSON verified; 250m spatial fallback cached in `soil_spatial_estimates`, never overwriting `FarmerSoilHealthCard`.
- **DES Kerala / DESAGRI / UPAg & PPAC:** Portal HTML / downloadable CSVs; `ProductionIngestor` and `FuelIngestor` ingest verified CSVs with unit and yield-ratio validation.

---

## 6. Feature Engineering, Forecasting & Validation Safeguards

- **Leakage Prevention:** `load_weather_series_for_district` strictly filters `observation_type == "HISTORICAL_DAILY"`; `build_causal_features` uses only `observation_date <= origin_date`; `XGBoostForecaster` imputes missing values strictly from training-slice medians.
- **Two Separate Prediction Systems:**
  - **Market Price:** `naive`, `seasonal_naive`, `moving_average`, `ets`, `sarima`, `xgboost`, `ensemble` (`ValidatedEnsembleForecaster`) across `daily` (7/14/30d) and `monthly` horizons.
  - **Crop Yield:** `YieldForecaster` (`ridge`, `random_forest`, `xgboost`) evaluated with chronological expanding-window validation against rolling historical mean, keeping `YieldEstimationService` as deterministic fallback.
- **Strict Promotion Gate:** Fixed `backtesting.py` from `1.02 * base_rmse` tolerance to strict `res.rmse < base_rmse * (1.0 - min_rmse_improvement)` and `res.mae <= base_mae`.

---

## 7. Verification Results

- **Backend:** `.\.venv\Scripts\python.exe -m pytest -q` → **`246 passed`** (including `test_m6_ingestion_pipeline.py`, `test_m6_prediction_engine.py`, `test_m6_api_and_integration.py`, and all M1–M5 regression tests).
- **Frontend:** `flutter test --no-pub` → **`129` tests passed (`All tests passed!`)**.

---

## 8. Known Limitations & Remaining Operational Tasks

1. **Historical Backfill Execution:** Multi-year AGMARKNET CSVs, DES/UPAg production CSVs, and PPAC fuel CSVs must be supplied/imported into Supabase PostgreSQL before `ForecastModelVersion` or `YieldForecaster` can promote ML models in production.
2. **Open-Meteo Commercial License:** Required before commercial production deployment.
3. **Background Scheduler:** `ENABLE_BACKGROUND_SCHEDULER=True` enables automated periodic runs in `DataIngestionScheduler`.
