# M6.1 — Agry-Key Agricultural Data Coverage & Readiness Audit

**Audit Date:** 2026-12-07  
**Branch:** `feature/phase2-hybrid-crop-allocation`  
**Mode:** Strictly Read-Only Audit (zero application code changes, zero migrations, zero DB writes, zero secret exposure).  

---

## 1. Executive Summary

Agry-Key already has a well-structured Phase 1–5 intelligence architecture (models, ingestion pipelines, validation, causal feature builder, walk-forward backtester, model registry, and deterministic suitability/yield/cost services). However, **actual data readiness for M6 (Hybrid Yield + Market Price + Profitability Prediction) is currently NOT met**:

1. **Live Supabase PostgreSQL (`47` tables) has `0` rows** across all 15 agricultural intelligence, soil, weather, fuel, market price, cultivation cost, crop suitability, and forecasting tables. Only user/onboarding tables (`users`, `farmer_profiles`, `agricultural_plots`, `aquaculture_units`, `otp_records`, `alembic_version`) contain data.
2. **Legacy local SQLite (`backend/agry_key.db`)** holds only **38** `market_price_trends` rows (all from a single day `2026-12-03`, `Palakkad` district only, `3` mandis, `33` commodities, `100%` missing `arrival_quantity`) and **1** `official_fertilizer_mrp` row.
3. **External source reality check:**
   - `data.gov.in` resource `9ef84268-d588-465a-a308-a864a43d0070` returns **HTTP 200 JSON** (`6,160` records on `07/12/2026`), **but is a current-day rolling snapshot only** (no multi-year historical archive) and **does not include `arrival_quantity`**.
   - **Open-Meteo** (Archive + Forecast) and **SoilGrids v2.0** both return **HTTP 200 JSON** without API keys and are immediately usable for historical weather, ET0, soil moisture, and spatial soil fallback.
   - **AGMARKNET Portal**, **IMD Mausam**, **Soil Health Card Portal**, **PPAC**, and **UPAg/DESAGRI** return HTML portals rather than open REST JSON APIs; they require official bulk CSV/XLSX imports, dedicated `data.gov.in` resource IDs, or institutional feeds.
4. **Forecasting readiness:** `XGBoostForecaster` already wires 30-day weather features (`weather_rain_sum_30d`, `weather_temp_mean_30d`, `weather_et0_mean_30d`) and arrival features (`arrival_lag_0`, `arrival_mean_3`), **but cannot train** until multi-year historical price, weather, and arrival/production series are ingested. Additionally, the backtesting gate (`backtesting.py:221`) currently allows `rmse <= base_rmse * 1.02`, which should be tightened to strictly outperform the baseline (`<= base_rmse`).

---

## 2. Existing Architecture

### 2.1 Ingestion Layer (`backend/app/intelligence/ingestion/` & `backend/app/services/`)
- **`AgmarknetFetcher`** (`backend/app/services/agmarknet_fetcher.py`): Official `data.gov.in` client with pagination, retries, rate-limit handling, secret redaction (`redact_secrets`), and canonical query mapping (`Kerala` → `Keralam`, `Palakkad` → `Palakad`).
- **`MarketIngestor`** (`backend/app/intelligence/ingestion/market_ingestor.py`): Idempotent append-only ingestion into `MarketPriceTrend`, raw payload archiving into `MarketPriceRawRecord`, resumable pagination via `IngestionCheckpoint`, and run telemetry via `IngestionRun`.
- **`WeatherIngestor`** (`backend/app/intelligence/ingestion/weather_ingestor.py`): Fetches Open-Meteo Historical Archive (`DAILY_ARCHIVE_VARS` + hourly `soil_moisture_0_to_7cm`) and 7-day Forecast into `WeatherObservation` using district centroids (`DISTRICT_CENTROIDS`).
- **`CostIngestor`** (`backend/app/intelligence/ingestion/cost_ingestor.py`): CSV-based ingestion into `CultivationCostRecord`.
- **`DataIngestionScheduler`** (`backend/app/intelligence/ingestion/scheduler.py`): Coordinates Jobs A–D (market, weather, cost, stale-marking) with thread locking.
- **`FUTURE_DATASET_ADAPTERS`** (`backend/app/intelligence/ingestion/dataset_adapters.py`):
  - Implemented: `daily_mandi_prices`, `historical_rainfall`, `cultivation_costs`, `soil_characteristics`.
  - **Not implemented (`implemented=False`):** `daily_mandi_arrivals`, `district_crop_production`, `crop_yield_stats`.
  - **Missing altogether:** No adapter, ingestor, or scheduler exists for **`FuelPriceIndex`** or **`TransportCostIndex`**.

### 2.2 Database Models (`backend/app/models/`)
- **Soil (`soil.py`):** `DistrictSoilSurvey`, `FarmerSoilHealthCard`.
- **Weather (`climate.py`):** `WeatherObservation`, `HistoricalClimateData`.
- **Economics & Market (`economics.py`):** `MarketPriceTrend`, `MarketPriceRawRecord`, `CultivationCostRecord`, `CropCost`, `CropSuitability`, `FuelPriceIndex`, `TransportCostIndex`, `FertilizerPriceIndex`, `FeedPriceIndex`, `LabourRateIndex`, `ElectricityTariffIndex`.
- **Forecasting (`forecasting.py`):** `ForecastModelVersion`, `PriceForecastHistory`.
- **Ingestion Telemetry (`ingestion.py`):** `IngestionRun`, `IngestionCheckpoint`, `DataQualityReport`.
- **Missing Table:** No dedicated historical **`DistrictCropProduction`** / **`CropYieldHistory`** time-series table exists (only static `CropCost.expected_yield_quintals_per_acre`).

### 2.3 Agronomic, Yield, Cost & API Services
- **`AgriculturalDataService`** (`backend/app/services/agricultural_data_service.py`): Bundled Kerala/Palakkad `CropAgronomicProfile` benchmarks, `ICAR_SHC_LIMITS`, `OFFICIAL_DATA_SOURCES` registry, and 11 bundled district `soil_survey.json` files (`backend/app/core/regions/`).
- **`YieldEstimationService`** (`backend/app/services/yield_estimation_service.py`): Deterministic `Baseline Yield × Bounded Adjustment Multiplier` (no ML regression).
- **`CultivationCostService`** (`backend/app/services/cultivation_cost_service.py`): 13 standardized cost categories with Decimal precision.
- **`DLForecastingClient`** (`backend/app/services/dl_forecasting_client.py`): Legacy client that fails closed (`status: "unavailable"`) when no local/remote model is present.
- **Routers:** `data_quality.py` (`/api/v1/data-quality`), `models.py` (`/api/v1/models/status`, `/api/v1/models/metrics`, `/api/v1/models/backtest`, `/api/v1/models/promote`), `market.py`, `weather.py`, `soil.py`, `decision.py`.

---

## 3. Actual Database Coverage

### 3.1 Read-Only Queries Executed
1. **Configured Live Supabase PostgreSQL (`backend/.env`):**
   ```sql
   SELECT COUNT(*) FROM <table_name>;
   ```
   Inspected all `47` tables via SQLAlchemy `inspect(engine)` + `SELECT COUNT(*)`.
2. **Legacy Local SQLite (`backend/agry_key.db`):**
   ```sql
   SELECT COUNT(*) AS total,
          MIN(observation_date) AS min_obs,
          MAX(observation_date) AS max_obs,
          COUNT(DISTINCT commodity_name) AS n_comm,
          COUNT(DISTINCT mandi_name) AS n_mandis,
          COUNT(DISTINCT district) AS n_dist,
          COUNT(DISTINCT state) AS n_states,
          SUM(CASE WHEN arrival_quantity IS NULL THEN 1 ELSE 0 END) AS null_arr,
          SUM(CASE WHEN modal_price IS NULL THEN 1 ELSE 0 END) AS null_modal
   FROM market_price_trends;
   ```

### 3.2 Verified Coverage Summary

| Dataset | Supabase Postgres (`backend/.env`) | Legacy Local `agry_key.db` | Bundled Static Files | Notes / Gaps |
| :--- | :---: | :---: | :---: | :--- |
| **Soil — `farmer_soil_health_cards`** | **0** | **0** | N/A | No farmer SHC records ingested/uploaded yet. |
| **Soil — `district_soil_surveys`** | **0** | **0** | `11` `soil_survey.json` files (6 Kerala, 5 TN) | JSONs provide static taluk baselines (`ESTIMATED`); DB table is empty. |
| **Weather — `weather_observations`** | **0** | **0** | N/A | Open-Meteo archive/forecast ingestor exists but has not populated DB. |
| **Weather — `historical_climate_data`** | **0** | **0** | N/A | 20-year baseline table is empty. |
| **Fuel — `fuel_price_index`** | **0** | **0** | N/A | No ingestor/API integration exists. |
| **Transport — `transport_cost_index`** | **0** | **0** | N/A | No distance/fuel transport rows populated. |
| **Markets — `market_price_trends`** | **0** | **38** | N/A | SQLite has 38 rows, single date `2026-12-03`, `Palakkad` only, 3 mandis, 33 commodities, **100% NULL `arrival_quantity`**, 0% NULL `modal_price`, 0 duplicates. |
| **Markets Raw — `market_price_raw_records`** | **0** | **38** | N/A | 1:1 raw archive of the 38 SQLite rows. |
| **Costs — `cultivation_cost_records`** | **0** | **0** | `crop_costs_template.csv` (template only) | No historical cost records in DB. |
| **Production/Yield — `crop_costs` / Yield History** | **0** | **0** | Literature ranges in `agricultural_data_service.py` | No district-year crop production/yield time-series table or rows. |
| **Forecasting — `forecast_model_versions` & `price_forecast_history`** | **0** | **0** | N/A | Zero trained/evaluated models in DB. |
| **Telemetry — `ingestion_runs` / `data_quality_reports`** | **0** | **3** runs / **2** reports | N/A | SQLite had 1 FAILED + 2 SUCCESS runs on `2026-12-03`. |

---

## 4. External Source Availability

Live read-only HTTP probes were executed on `2026-12-07` (without exposing any API keys):

| Source | Official URL | API Availability & Format | Auth / Key | Licensing & Permitted Usage | Historical Data & Frequency | Geo Resolution & Pagination/Limits | Integrated in Agry-Key? |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **data.gov.in (AGMARKNET Daily)** | `https://api.data.gov.in/resource/9ef84268-d588-465a-a308-a864a43d0070` | **Verified HTTP 200 JSON** | `DATA_GOV_IN_API_KEY` (configured & working) | Government Open Data License – India (GODL) | **Current-day snapshot only** (`07/12/2026`, `total=6160`); updated intraday. **No historical archive** and **no `arrival_quantity`**. | Mandi-level; ~6,000 offset limit; requires `Keralam`/`Palakad` & `.keyword` filters. | **Yes** (`AgmarknetFetcher` + `MarketIngestor`) |
| **AGMARKNET Portal** | `https://agmarknet.gov.in/` | **HTTP 200 HTML** (SPA/web portal; no public JSON REST API) | None for web UI | Govt. of India / Directorate of Marketing & Inspection | Multi-year historical prices & **arrivals** via web query/export | Mandi-level, daily | **No** (only via `data.gov.in`) |
| **Open-Meteo (Archive & Forecast)** | `https://archive-api.open-meteo.com/v1/archive`, `https://api.open-meteo.com/v1/forecast` | **Verified HTTP 200 JSON** | None for non-commercial | CC BY 4.0 (non-commercial free; paid plan for commercial) | Archive: 1940–present (2–5d lag); Forecast: 7–16 days; daily + hourly (`soil_moisture_0_to_7cm`, `et0_fao_evapotranspiration`) | Gridded (~9–25 km); rate-limited on free tier | **Yes** (`WeatherIngestor` + `DataFetcherService`) |
| **SoilGrids v2.0 (ISRIC)** | `https://rest.isric.org/soilgrids/v2.0/properties/query` | **Verified HTTP 200 JSON** (`clay`, `nitrogen`, `phh2o`, `sand`, `soc`) | None | CC BY 4.0 | Static spatial soil property predictions (multiple depths, e.g., `0-5cm`) | 250m spatial grid; rate-limited public REST API | **No** |
| **Soil Health Card Portal** | `https://soilhealth.dac.gov.in/` | **HTTP 200 HTML** (no open public JSON API verified) | Portal login / institutional | DAC&FW Govt. of India | Periodic farmer/block SHC test cycles | Village/farmer/district | **Manual/Model only** (`FarmerSoilHealthCard`, `ICAR_SHC_LIMITS`) |
| **IMD (Mausam / DSP)** | `https://mausam.imd.gov.in/`, `https://dsp.imdpune.gov.in/` | **HTTP 200 HTML** (bulk gridded/station data via DSP portal request) | DSP registration/approval for bulk | IMD/MoES Govt. of India; bulk redistribution restricted | Long-term daily rainfall/temp archives & normals | Station / 0.25° gridded | **Norms only** (metadata in `OFFICIAL_DATA_SOURCES`) |
| **PPAC (Petrol & Diesel)** | `https://ppac.gov.in/` | **HTTP 200 HTML** (reports/tables/PDFs; no open JSON REST API verified) | None for public reports | PPAC / MoPNG Govt. of India | Daily/fortnightly/monthly state & metro retail prices | State / metro / OMC depot | **Model only** (`FuelPriceIndex`, 0 rows, no ingestor) |
| **Govt. Crop Production Stats (UPAg / DESAGRI / DES Kerala)** | `https://upag.gov.in/`, `https://data.desagri.gov.in/`, `https://ecostat.kerala.gov.in` | **HTTP 200 HTML** (portals + downloadable CSV/XLS; some `data.gov.in` datasets exist separately) | None for public portal downloads | GODL / State Govt. attribution | Annual / seasonal (Kharif/Rabi/Summer) area, production, yield | District-season-crop | **No** (`district_crop_production` & `crop_yield_stats` adapters unimplemented) |

---

## 5. Data Quality Assessment

1. **Completeness:** Currently **0%** in active Supabase PostgreSQL for all time-series/agronomic tables; **100% missing `arrival_quantity`** in legacy SQLite market rows.
2. **Temporal Depth:** Multi-year historical price series (`>= 24–36` monthly periods or `>= 180` daily periods) do **not** exist yet in DB because `9ef84268-d588-465a-a308-a864a43d0070` only serves the current day.
3. **Unit & Provenance Hygiene:** Strong existing safeguards (`VALID_PRICE_UNITS`, `to_unit_aware_quintal_price`, `DataQuality`, `ValidationStatus`, `dedupe_key` uniqueness, `MarketPriceRawRecord` hashing).
4. **Spatial Precision:** Weather ingestion relies on `DISTRICT_CENTROIDS` (12 districts in Kerala/TN); farm-level coordinates exist on `FarmerProfile` but are not yet joined to `WeatherObservation` or `SoilGrids`.

---

## 6. Existing Forecasting Capabilities

Audited `feature_builder.py`, `models.py`, `price_forecaster.py`, and `backtesting.py`:

1. **Algorithms in `MODEL_REGISTRY`:**
   - Baselines: `naive` (last value), `seasonal_naive` (`P_{t+h-m*s}`), `moving_average` (window=3).
   - Statistical: `ets` (Holt-Winters damped trend, seasonal when `>= 2*s` and `missing_ratio <= 0.1`), `sarima` (`SARIMAX(1,1,0)(1,0,0,s)` when `>= 2*s+2`).
   - ML: `xgboost` (`XGBRegressor`, `n_estimators=60`, `max_depth=3`, `lr=0.08`).
2. **Current Input Features (`FEATURE_COLUMNS_BASE` + `WEATHER_FEATURE_COLUMNS`):**
   - Price lags: `price_lag_0, 1, 2, 3, 6, 12`
   - Rolling stats: `rolling_mean_3, 6, 12`, `rolling_std_3, 6`
   - Arrivals & spread: `arrival_lag_0`, `arrival_mean_3`, `price_spread_pct`
   - Calendar: `target_month`, `target_month_sin`, `target_month_cos`, `kerala_season_code`, `origin_year`, `horizon`
   - Weather (optional): `weather_rain_sum_30d`, `weather_temp_mean_30d`, `weather_et0_mean_30d`
3. **Explanatory Variable Usage:**
   - **Weather:** Wired into `XGBoostForecaster` only; currently unused because `weather_observations` is empty.
   - **Soil:** **Not included** in price forecasting.
   - **Fuel prices:** **Not included** in price forecasting or transport cost updates.
   - **Market arrivals:** Wired in `feature_builder.py`, but always `NaN` from `data.gov.in` resource `9ef84268-d588-465a-a308-a864a43d0070`.
4. **Horizons & Requirements:** Configurable `frequency` (`daily`, `weekly`, `monthly`) and `horizon` (API `1..24`, default `6`). Requires `observed_count >= 6` and `n > horizon + 3` for backtesting; `xgboost` requires `>= 10` valid training rows.
5. **Missing-Value Handling:** Price grid preserves `NaN` (no interpolation); `XGBoostForecaster` imputes feature `NaN`s using **training-slice medians** (zero leakage).
6. **Evaluation & Promotion Safeguards:**
   - Expanding-window chronological walk-forward validation (`target_date <= origin_date`), `MIN_WALK_FORWARD_FOLDS = 3`.
   - Metrics: `MAE`, `RMSE`, `MAPE`, `sMAPE`, `bias`, `directional_accuracy`, `interval_coverage` (empirical 80% conformal intervals from prior fold residuals).
   - Models are registered as `VALIDATED` or `REJECTED`; `PROMOTED` requires explicit approval.
   - **Defect Found:** `backtesting.py:221` uses `passes = (res.rmse <= base_rmse * 1.02) and (res.mae <= base_mae * 1.05)`, which permits a 2% RMSE / 5% MAE *worse* score than the baseline to pass!

---

## 7. Missing Capabilities

1. **Automated Multi-Year Historical Market Price & Arrival Backfill** (daily snapshots alone cannot build 24–36 month training series).
2. **District Crop Production & Yield History** (`DistrictCropProduction` model + ingestor from DESAGRI/DES Kerala/UPAg).
3. **Fuel Price & Dynamic Transport Cost Ingestion** (`FuelPriceIndex` ingestor + distance-based `TransportCostIndex` computation).
4. **Spatial Soil Fallback Integration** (SoilGrids v2.0 client when `FarmerSoilHealthCard` and `DistrictSoilSurvey` are absent).
5. **ML Crop Yield Prediction Engine** (currently only rule-based `YieldEstimationService`).
6. **Strict Baseline-Beating Promotion Gate** (`RMSE < best_baseline_rmse` or `<=` without 2% tolerance).

---

## 8. Data Leakage Risks

1. **Future-Weather Leakage:** Using target-month weather (`t+h`) instead of weather strictly observed at `date <= origin_date` (or genuine forecast issued at `<= origin_date` with forecast-horizon metadata).
2. **Future-Production/Arrival Leakage:** Joining annual/seasonal crop production statistics before their official release date (must align by official publication/harvest-cutoff date, not crop calendar year start).
3. **Target-Scope Leakage in Yield/Price Coupling:** Feeding realized future `modal_price` or realized `yield` into concurrent models; predicted yield at `t` can only use inputs available at `t_sowing` or `origin_date`.
4. **Imputation & Scaling Leakage:** Computing medians/scalers across the full dataset instead of inside each expanding walk-forward training fold (already avoided in `XGBoostForecaster`, must be preserved in M6).

---

## 9. Proposed Feature Architecture

### 9.1 Production / Yield Model Features (Target: `yield_tonnes_per_ha` at district-season-crop or plot-season-crop)
- **Soil properties (direct):** `ph_level`, `organic_carbon_percent`, `nitrogen_kg_ha` (or status encoding), `phosphorus_kg_ha`, `potassium_kg_ha`, `soil_type` (with provenance: Farmer SHC > District Survey > SoilGrids v2.0).
- **Crop characteristics (direct):** `crop_id`, `growing_season` (`Virippu`/`Mundakan`/`Puncha` or `Kharif`/`Rabi`/`Summer`), `crop_duration_days`, `water_requirement`, `irrigation_available` (tri-state).
- **Causal weather features (direct, computed strictly `<= prediction_date`):**
  - Cumulative rainfall: `rain_sum_7d`, `rain_sum_30d`, `rain_sum_60d`, `rain_sum_90d`.
  - Temperature anomalies: `temp_mean_30d - climatology_30d`, `heat_stress_days_gt_35c_30d`.
  - Water balance: `et0_sum_30d`, `rain_minus_et0_30d`, `soil_moisture_0_to_7cm_mean_14d`.
- **Agronomic & historical context (direct):** `sowing_month_sin/cos`, `cultivated_area_ha`, `lagged_district_yield_t_ha` (from prior completed seasons only).

### 9.2 Market Price Model Features (Target: `modal_price_{t+h}`)
- **Direct inputs:**
  - Historical `modal_price` lags & rolling mean/std (`1, 2, 3, 6, 12` periods) and `price_spread_pct`.
  - Historical `arrival_quantity` lags & rolling mean (`arrival_lag_0`, `arrival_mean_3`, `arrival_yoy_ratio` when available).
  - Deterministic target calendar: `target_month_sin/cos`, `kerala_season_code`, `horizon`.
  - Causal weather shocks up to `origin_date`: `rain_anomaly_30d`, `rain_sum_60d`, `rain_sum_90d`.
  - Market-level spatial context: `mandi_id` / `district` encoding, `mandi_vs_state_price_basis_lag_0` (historical spread vs state average).
- **Indirect inputs (via Production/Supply & Logistics layers, NOT raw collinear dumps):**
  - Verified regional supply/production estimates (`expected_regional_production_lagged` or `sown_area_anomaly` published prior to `origin_date`) act as supply-shift indicators.
  - Fuel/diesel prices (`diesel_rate_per_liter`) should **not** be forced into short-series price ML models where they add noise; instead, they enter **explicitly through the transparent Logistics/Cost layer** (and optionally as a tested exogenous feature only if walk-forward validation proves improvement).

### 9.3 Logistics & Profitability Layer (Deterministic Accounting, Not Black-Box ML)
- **Transport cost (`INR`):** `distance_km * (1 / vehicle_km_per_liter) * diesel_rate_per_liter * round_trip_factor` (or per-quintal `cost_per_trip / load_quintals`), using `FuelPriceIndex` + `TransportCostIndex`.
- **Cultivation cost (`INR`):** Sum of 13 standardized categories from `CultivationCostService`.
- **Net Profit (`INR`):** `(Expected_Yield_t_ha * Area_ha * 10_qtl_per_tonne * Forecasted_Modal_Price_per_qtl) - Cultivation_Cost - Transport_Cost`, propagated with lower/expected/upper uncertainty bounds.

---

## 10. Proposed Model Architecture

### 10.1 Separate Specialized Models
1. **Crop Yield Model (Cross-sectional / Panel Regression):**
   - **Baseline:** District-Crop-Season 5-year rolling mean yield (or DES/KAU benchmark).
   - **Candidates:** Ridge/Lasso regression (interpretable baseline for small `N`), **LightGBM / XGBoost** (when `N >= 100` district-season-crop observations exist).
2. **Market Price Model (Time-Series / Panel Forecasting):**
   - **Baselines:** `naive`, `seasonal_naive`, `moving_average`.
   - **Statistical:** `SARIMA` / `ETS` (univariate, strong when exogenous series are sparse).
   - **Gradient Boosted Trees:** `XGBoost` / `LightGBM` (global or commodity-group panel model with lag + arrival + weather + calendar features).
   - **Validated Ensemble:** Inverse-RMSE or median blend of top-performing diverse families (e.g., `SARIMA` + `LightGBM`/`XGBoost`), **only** if the ensemble strictly beats every constituent and the best baseline on out-of-sample walk-forward validation.
3. **Logistics & Profitability Layer:** Transparent deterministic accounting combining Yield × Price − Cultivation Cost − Fuel-indexed Transport Cost.

### 10.2 Evaluation & Promotion Gate Policy
- **Metrics:** `MAE`, `RMSE`, `MAPE` / `sMAPE` (prefer `sMAPE` when prices vary widely), `bias`, `directional_accuracy`, and `80% prediction interval coverage` (conformal quantiles from out-of-sample residuals).
- **Validation:** Expanding-window chronological walk-forward validation (`>= 3` folds minimum; `>= 6–12` folds for production promotion), reported per **horizon** (`h=1, 3, 6`) and per **commodity/market** slice.
- **Strict Gate Rule:** **Never promote or deploy** any model that fails to strictly outperform (`RMSE < best_baseline_rmse` and `MAE <= best_baseline_mae`) the appropriate baseline (`seasonal_naive` / `naive` for price; rolling historical mean for yield).

---

## 11. Prioritized Implementation Roadmap (M6.2 – M6.7)

| Milestone | Scope | Key Deliverable |
| :--- | :--- | :--- |
| **M6.2** | **Data Foundation & Backfill** | Populate Supabase Postgres with Open-Meteo historical weather (5–10 yrs for priority districts), import historical AGMARKNET CSV/archive prices + arrivals, add `DistrictCropProduction` model + DES/UPAg CSV ingestor, and add `FuelPriceIndex` ingestor/CSV loader. |
| **M6.3** | **Spatial Soil & Feature Store** | Integrate SoilGrids v2.0 fallback client (tagged `ESTIMATED`), expand `feature_builder.py` with 7/30/60/90d rainfall, temp anomalies, ET0 balance, and strict `origin_date` causal checks. |
| **M6.4** | **Market Price Forecasting Upgrade** | Add LightGBM / panel-XGBoost & validated ensemble, tighten `backtesting.py` promotion gate (`RMSE < best_baseline_rmse`), run multi-horizon walk-forward benchmarks on backfilled data. |
| **M6.5** | **Hybrid Crop Yield Model** | Train & walk-forward validate crop yield regression (Ridge + LightGBM/XGBoost) against DES/KAU rolling-mean baseline; wire into `YieldEstimationService` with fallback to deterministic baseline when insufficient data. |
| **M6.6** | **Fuel-Indexed Logistics & Profit Engine** | Wire `FuelPriceIndex` → `TransportCostIndex` → `CultivationCostService` → `FinancialDecisionService` with propagated yield × price uncertainty bounds. |
| **M6.7** | **End-to-End Decision Integration & Monitoring** | Expose data-coverage & model-evaluation dashboards via `/api/v1/data-quality` & `/api/v1/models`, schedule automated daily ingestion + drift/coverage alerts. |

---

## 12. Exact Files to Modify in M6.2

- `backend/app/models/economics.py` (add `DistrictCropProduction` / `CropYieldHistory` model; verify indexes on `FuelPriceIndex`)
- `backend/app/intelligence/ingestion/dataset_adapters.py` (implement `daily_mandi_arrivals`, `district_crop_production`, `crop_yield_stats`, and `fuel_prices` adapters)
- `backend/app/intelligence/ingestion/market_ingestor.py` (support historical CSV/bulk AGMARKNET backfill with arrival quantities)
- `backend/app/intelligence/ingestion/weather_ingestor.py` (support multi-year chunked Open-Meteo backfill for all `DISTRICT_CENTROIDS`)
- `backend/app/intelligence/ingestion/scheduler.py` (wire fuel & historical backfill jobs)
- `backend/app/intelligence/evaluation/backtesting.py` (tighten validation gate from `1.02` / `1.05` tolerance to strict baseline outperformance)
- `backend/alembic/versions/` (new migration for `DistrictCropProduction` / yield history table)
- `backend/tests/` (new M6.2 ingestion & backfill integrity tests)

---

## 13. Risks & Unresolved Questions

1. **Historical AGMARKNET Data Acquisition:** `data.gov.in` resource `9ef84268-d588-465a-a308-a864a43d0070` has no historical archive and no `arrival_quantity`. How will historical 3–5 year mandi prices and arrivals be sourced (e.g., manual/scripted AGMARKNET portal export, CEDA Ashoka dataset, or a separate `data.gov.in` historical resource ID)?
2. **Open-Meteo Commercial Licensing:** Open-Meteo's free tier is CC BY 4.0 **non-commercial**. If Agry-Key operates commercially, either an Open-Meteo commercial license or IMD DSP gridded data access will be required.
3. **PPAC Fuel Price Automation:** `ppac.gov.in` has no verified public JSON API; we need either a periodic CSV/XLSX parser for PPAC published tables or an authorized fuel-price feed.
4. **Soil Health Card Access:** Farmer SHC data is gated behind portal auth; until farmers upload SHCs or state STL bulk exports are obtained, yield models must rely on `DistrictSoilSurvey` + SoilGrids v2.0 (clearly labeled `ESTIMATED`).
