# Agry-Key M6.7 — Agricultural Knowledge Base & Location-Driven Intelligence

**Branch:** `feature/m6-7-agricultural-knowledge-base` (from `main` `354529a`)  
**Status:** Implemented and tested locally (SQLite & Flutter). **Production Supabase remains unpopulated; production cron remains disabled pending owner approval.**

---

## 1. Agricultural Data Architecture

```text
Flutter GPS / Confirmed Farm Location (LocationService, AppState)
  └─ POST /api/v1/decision/auto-recommend
       └─ resolve_location_agricultural_context() [6-tier geographic hierarchy]
            1. FARM_LEVEL (FarmerProfile, AgriculturalPlot, FarmerSoilHealthCard)
            2. NEARBY_OBSERVATIONS (SoilGrids 250m cache, nearby mandi records)
            3. BLOCK_TALUK (sub_district / taluk surveys)
            4. DISTRICT (WeatherObservation, MarketPriceTrend, FuelPriceIndex, DistrictCropProduction, CultivationCostRecord)
            5. STATE (State-level fallback)
            6. REGIONAL_BASELINE (Explicitly tagged, never misrepresented as field-level)
            └─ DecisionOrchestrationService.plan_farm_decisions() [Authoritative M1–M6 Engine]
                 └─ Profit-ranked AutoDecisionResponse (net profit, difference vs original, costs, risks, provenance)
```

---

## 2. Data Source Inventory & Actual Production Coverage (Supabase)

| Dataset | Table Name(s) | Current Supabase Rows | Earliest / Latest Dates | Source & Provenance | Automated Updates |
| :--- | :--- | :---: | :--- | :--- | :--- |
| **AGMARKNET Market Prices** | `market_price_raw_records`, `market_price_trends` | `0`, `0` | None / None | `data.gov.in` (`OFFICIAL_SOURCE`) | Worker ready (`disabled`) |
| **Weather Obs & Forecasts** | `weather_observations`, `historical_climate_data` | `0`, `0` | None / None | Open-Meteo (`HISTORICAL_OBSERVATION` / `FORECAST_ESTIMATE`) | Worker ready (`disabled`) |
| **Petrol & Diesel Prices** | `fuel_price_index`, `transport_cost_index` | `0`, `0` | None / None | PPAC (`OFFICIAL_SOURCE`) | Worker ready (`disabled`) |
| **Soil & SoilGrids** | `soil_spatial_estimates`, `district_soil_surveys`, `farmer_soil_health_cards` | `0`, `0`, `0` | None / None | SHC (`FARMER_LABORATORY`), Survey (`DISTRICT_SURVEY_ESTIMATE`), SoilGrids (`SOILGRIDS_SPATIAL_ESTIMATE`) | Worker ready (`disabled`) |
| **Crop Production & Area** | `district_crop_productions` | `0` | None / None | DES / UPAg (`OFFICIAL_SOURCE`) | Worker ready (`disabled`) |
| **Cultivation Cost Benchmarks** | `cultivation_cost_records`, `crop_costs` | `0`, `0` | None / None | KAU / Cost CSV (`OFFICIAL_SOURCE`) | Worker ready (`disabled`) |
| **Farmer-Submitted Records** | `users`, `farmer_profiles`, `agricultural_plots`, `aquaculture_units` | `1`, `1`, `2`, `2` | Present | Farmer onboarding (`FARMER_SUBMITTED`) | Live via onboarding API |

---

## 3. Standalone Ingestion Commands & Scheduler

- **Daily Ingestion (Dry-Run / Isolated Test):**
  - `python scripts/run_daily_ingestion.py --mode daily --dry-run`
  - `python scripts/run_daily_ingestion.py --mode daily --districts Palakkad,Thrissur,Ernakulam`
- **Historical Backfill (Resumable):**
  - `python scripts/run_daily_ingestion.py --mode backfill --districts Palakkad,Thrissur,Ernakulam --days-back 365`
- **Operational Timezone:** `Asia/Kolkata` (`IST`).
- **Scheduler Isolation:** `DataIngestionScheduler.run_full_cycle()` wraps each job (`market`, `weather`, `forecast_weather`, `soil_spatial`, `fuel`, `production`, `cost`, `processing`, `freshness_and_drift`) in `_run_isolated_step()` with a non-blocking `threading.Lock` so a single source failure cannot block unrelated sources.
- **GitHub Actions Workflow:** [.github/workflows/daily-ingestion.yml](file:///d:/Agry-key/.github/workflows/daily-ingestion.yml) is configured for `workflow_dispatch` only; the daily `schedule` (`30 0 * * *`, 06:00 IST) remains commented out and disabled until owner approval.

---

## 4. Environment Variables

- `DATABASE_URL` — PostgreSQL connection string (`sslmode=require` on Supabase).
- `ENABLE_BACKGROUND_SCHEDULER` — Must remain `false` on sleeping Render Free instances; use external cron (`run_daily_ingestion.py`) instead.
- `PRIORITY_DISTRICTS` — Comma-separated districts (e.g., `Palakkad,Thrissur,Ernakulam`).
- `MARKET_STALE_HOURS` — Hours before `LIVE` market rows transition to `STALE` (default `48`).
- `DATA_GOV_IN_API_KEY`, `DATA_GOV_IN_RESOURCE_ID` — AGMARKNET `data.gov.in` credentials (server-side only).
- `FUEL_PPAC_CSV_PATH`, `CROP_PRODUCTION_CSV_PATH` — Optional CSV paths for PPAC fuel and DES/UPAg production imports.

---

## 5. Retry, Recovery, Data-Quality API & Model Refresh Policy

- **Retry & Recovery:** `retry_with_backoff()` uses bounded exponential backoff (`max_retries=3`, `base_delay=1.0`, `max_delay=8.0`); deduplication uses SHA-256 `dedupe_key` unique constraints; `IngestionCheckpoint` tracks pagination offsets and earliest/latest observation dates.
- **Data-Quality API:** `GET /api/v1/data-quality/status` reports `total_records`, `valid_records`, `flagged_records`, `rejected_records`, `missing_field_pct`, `earliest_observation_date`, `latest_observation_date`, `last_fetched_at`, `failed_ingestion_count`, `total_duplicate_skipped_count`, provenance classifications, and secret-redacted checkpoint/run logs.
- **Model Refresh Policy:** ML models are **not** retrained blindly every day. `check_freshness_and_drift()` reconciles matured forecasts and checks MAPE drift; models are only updated after chronological split evaluation confirms improved performance over the current versioned model, preserving deterministic baselines as fallback.

---

## 6. Production Activation Procedure (Requires Explicit Owner Approval)

1. Merge `feature/m6-7-agricultural-knowledge-base` after CI passes (SQLite, PostgreSQL 16, Flutter).
2. Confirm Google Play Console package ID & upgrade Render Starter (`$7/mo`) + Supabase Pro (`$25/mo`) if approved.
3. Run initial backfill via `run_daily_ingestion.py --mode backfill` against Supabase (affecting `market_price_trends`, `market_price_raw_records`, `weather_observations`, `soil_spatial_estimates`, `cultivation_cost_records`, `ingestion_runs`, `ingestion_checkpoints`, `data_quality_reports`).
4. Enable the `schedule` trigger in `.github/workflows/daily-ingestion.yml` (or a Render Cron Job) and verify `GET /api/v1/data-quality/status`.
