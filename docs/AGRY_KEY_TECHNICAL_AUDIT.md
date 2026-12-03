# Agry-Key Technical Audit

**Audit Date:** 2026-12-03  
**Repository:** `https://github.com/Midhun-M-git/Agry-Key`  
**Branch:** `version-2-trial`  
**Target Region (Phase 1 Priority):** Palakkad District, Kerala, India  

---

## 1. Executive Summary

Agry-Key has completed foundational safety hardening (removal of hardcoded fake community posts, removal of synthetic 7-day price curve multipliers, removal of hardcoded weather/input-cost defaults, tester allowlist auth, deployment provenance lockdown, and initial English/Malayalam localization). However, inspecting the repository reveals that **automated data collection, append-oriented historical storage, data validation, real forecasting, automated crop candidate generation, comprehensive cost estimation, regional supply analysis, and federated learning are not yet built or have critical defects**.

In particular, several Phase 0/1 pipeline defects remain in the codebase today:
1. `backend/scripts/ingest_mandi_prices.py` **overwrites** `MarketPriceTrend` rows on every run (`if existing: existing.modal_price = ...`), destroying the time-series history required for price forecasting.
2. `backend/app/services/agmarknet_fetcher.py` omits `"fetched_at"` from its archival benchmark fallback records, causing `ingest_mandi_prices.py` to raise `KeyError: 'fetched_at'` when `DATA_GOV_IN_API_KEY` is absent.
3. `backend/app/services/data_fetcher.py:230` hardcodes `"is_fresh": True` on every record returned by `agmarknet_fetcher.fetch_live_mandi_prices()`, even when `is_live` and `is_fresh` are `False` (static `2026-03-15` archival data).
4. `backend/app/services/data_fetcher.py:158-176` compares `day["temperature_min_c"] <= 0` and `day["temperature_max_c"] >= 35` without `None` guards, risking `TypeError` when daily fields are null.
5. `backend/app/core/config.py` does not declare `DATA_GOV_IN_API_KEY`, so `os.getenv("DATA_GOV_IN_API_KEY")` fails to read keys placed in `backend/.env` unless exported in the OS shell.
6. No historical Open-Meteo archive ingestion, statistical data validation (IQR/MAD), raw-vs-normalized separation, ingestion run audit logging, or background job scheduler exists yet.

---

## 2. Existing Architecture

### 2.1 Technology Stack
- **Frontend:** Flutter / Dart (`Frontend/`), Riverpod (`flutter_riverpod`), HTTP client (`http`), `AppLocalizations` (`en`, `ml`).
- **Backend:** Python / FastAPI (`backend/app/main.py`), SQLAlchemy 2.0 ORM, Alembic migrations (`backend/alembic/`).
- **Database:** SQLite (`sqlite:///./agry_key.db`) for local development/testing; PostgreSQL (`psycopg2-binary`) for Render staging/production.
- **Forecasting Microservice:** `dl_microservice/` (FastAPI wrapper around `model.py` fail-closed stub `HeuristicBaselinePriceEstimator`).
- **LLM Advisory Agents:** `backend/app/agents/` (`data_checker.py`, `advisory.py`, `verifier.py`, `llm_client.py`) using HuggingFace Router (`Qwen/Qwen2.5-72B-Instruct`) or Gemini (`gemini-1.5-flash`).
- **Deployment (`render.yaml`):** Render Free Web Service (`agry-key-api`, Python 3.11.9, `ENVIRONMENT="staging"`, Singapore region) + Render Free PostgreSQL (`agry-key-db`), start command `sh -c "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT"`, liveness check `/api/v1/health/liveness`.

---

## 3. Existing Working Features (Verified)

Backend baseline suite: **93 / 93 tests passing** (`pytest backend/tests/`).

1. **Auth, Onboarding, & Security Guards** (`routers/auth.py`, `routers/onboarding.py`, `core/config.py`):
   - OTP verification with Twilio / MSG91 / tester allowlist (`TEST_LOGIN_NUMBERS` + `TEST_LOGIN_CODE` in staging only, rejected in production).
   - Startup check refuses Render + `development`/`test` environment; wildcard CORS rejected when deployed.
   - `verify_startup_provenance` blocks startup / marks `/health/readiness` 503 if `demo_seed` rows exist when deployed.
2. **Weather Current & 7-Day Short-Range Forecast** (`services/data_fetcher.py`, `routers/weather.py`):
   - `GET /api/v1/weather?lat=...&lng=...` fetches Open-Meteo current & 7-day forecast with fail-closed `status: "unavailable"` if unreachable or missing `temperature_2m` / `relative_humidity_2m`.
3. **Marketplace, Orders, Payments, Blockchain, Community, Schemes, Notifications**:
   - Product CRUD (`routers/marketplace.py`), concurrent-safe orders (`routers/orders.py`), Razorpay integration & PDF invoices (`routers/payment.py`), hash-chained ledger (`routers/blockchain.py`), user posts/comments (`routers/community.py`), unverified-scheme filtering in deployed envs (`routers/schemes.py`), ownership-checked alerts (`routers/notifications.py`, `services/alert_service.py`).
4. **Soil Survey & Health Cards** (`routers/soil.py`, `core/regions/`):
   - Regional `soil_survey.json` registry (including `palakkad/soil_survey.json` with 6 taluks: Alathur, Chittur, Palakkad, Ottapalam, Mannarkkad, Pattambi).
   - Farmer Soil Health Card CRUD (`FarmerSoilHealthCard`).
5. **Financial Crop Optimizer Foundation** (`services/financial_crop_optimizer.py`, `routers/advisory.py`):
   - `Decimal`-precision arithmetic for revenue, seed/fertilizer/labor + freight (`₹0.35/q/km + ₹30/q`), net profit, ROI, traceable metric provenance (`source_label`, `source_id`, `as_of`, `entered_by_farmer`), and strict `"Scenario, not a guarantee."` disclaimer.

---

## 4. Existing Incomplete or Broken Components

| # | Component / File | Issue Identified | Impact |
|---|---|---|---|
| 1 | `backend/scripts/ingest_mandi_prices.py:25-41` | Updates existing `(commodity, district, mandi)` row in place instead of appending dated historical rows. | Destroys time-series history needed for forecasting and backtesting. |
| 2 | `backend/app/services/agmarknet_fetcher.py:152-157` | Archival fallback omits `"fetched_at"`, `"variety"`, `"grade"`, `"arrival_date"`, `"arrival_quantity"`. | Crashes `ingest_mandi_prices.py` (`KeyError: 'fetched_at'`); lacks Agmarknet metadata. |
| 3 | `backend/app/services/data_fetcher.py:230` | Hardcodes `"is_fresh": True` on fallback records from `agmarknet_fetcher` whose `is_live=False, is_fresh=False`. | Violates data truthfulness; presents old `2026-03-15` benchmark archive as fresh. |
| 4 | `backend/app/routers/market.py:69-94` | Queries `MarketPriceTrend` without filtering to latest `observation_date` per commodity/mandi, omits `fetched_at`/`is_live`/`data_quality` in DB serialization, and has `source_id == None` ambiguity. | Returns mixed/historical rows as flat list without `LIVE/HISTORICAL/STALE` status. |
| 5 | `backend/app/services/data_fetcher.py:158-176` | `_build_weather_alerts` compares nullable `temperature_min_c` / `temperature_max_c` with integers without `None` check. | Throws `TypeError` on partial forecast arrays. |
| 6 | `backend/app/core/config.py` | Missing `DATA_GOV_IN_API_KEY`, scheduler config, and archive API config in Pydantic `Settings`. | Keys in `.env` are invisible to `os.getenv()` in `AgmarknetFetcher`. |
| 7 | `backend/app/models/climate.py` & Weather Ingestion | No daily historical weather table or Open-Meteo Historical Archive integration. | Cannot compute historical rainfall/temperature distributions or climate risk. |
| 8 | `backend/scripts/ingest_mfms_prices.py`, `ingest_ppac_prices.py` | Overwrite rows with static Python lists while stamping `updated_at=now` and `"Live ... Portal"` labels after HTTP 200 HTML checks. | Masks unparsed static lists as live updates and loses cost effective-date history. |
| 9 | `backend/app/data/crop_suitability_template.csv` & `crop_costs_template.csv` | Both CSVs are empty (headers only). `financial_crop_optimizer.py` returns `unavailable` unless caller passes `crop_candidates`. | Planner has no automated crop catalogue or candidate generation yet (Phase 3). |
| 10 | `dl_microservice/model.py` & `dl_forecasting_client.py` | Always returns `status: "unavailable"`. No horizon-specific harvest-date forecasting, baselines, or backtesting. | Harvest-date price forecasting does not exist yet (Phase 2). |
| 11 | Regional Supply & Federated Learning | Completely absent from codebase (`flwr` not installed, no farmer planning table). | Phases 5 & 7 targets. |
| 12 | `Frontend/lib/` Duplications | Duplicate `MarketPrice` class in `models/market_price.dart` vs `services/market_service.dart`; remaining `L10n.get` usage on secondary screens outside the 7 primary flows. | Minor maintenance debt; existing primary flows use `AppLocalizations`. |

---

## 5. Existing Database Schema Assessment

- **ORM / Migrations:** SQLAlchemy 2.0 (`Base` in `app/core/database.py`) + 9 Alembic migrations ending at `0bc899e9c67e`.
- **Note on `main.py:48`:** `Base.metadata.create_all(bind=engine)` runs alongside `alembic upgrade head` in `render.yaml`. New schema changes must always ship as proper Alembic migrations using `batch_alter_table` for SQLite/PostgreSQL compatibility.
- **Tables Relevant to Agricultural Intelligence:**
  - `market_price_trends`: Needs `variety`, `grade`, `arrival_date`, `observation_date`, `arrival_quantity`, `arrival_unit`, `data_quality`, `validation_status`, `validation_notes`, `is_live`, and unique `dedupe_key` for idempotent append-only ingestion.
  - Missing tables needed in Phase 1:
    - `market_price_raw_records`: Raw ingested payloads separated from normalized records.
    - `weather_observations`: Daily historical weather + short-range forecast archive with Open-Meteo variables and spatial precision metadata.
    - `cultivation_cost_records`: Append-oriented granular input cost observations (`crop`, `cost_category`, `amount`, `unit`, `district`, `effective_date`, `source`, `fetched_at`, `data_quality`, `validation_status`, `dedupe_key`).
    - `ingestion_runs` & `data_quality_reports`: Scheduling telemetry, failure reporting, and quality audits.

---

## 6. Data Source Availability Report

| Source | Status in Repo | Real Data Access Requirements | Notes |
|---|---|---|---|
| **data.gov.in AGMARKNET API** (`9ef84268-d588-465a-a308-a864a43d0070`) | Partially wired in `agmarknet_fetcher.py` | Requires `DATA_GOV_IN_API_KEY` env var + outbound HTTPS | Returns live/recent daily commodity prices with state, district, market, commodity, variety, grade, arrival_date, min/max/modal prices. |
| **Open-Meteo Forecast API** (`api.open-meteo.com/v1/forecast`) | Working in `data_fetcher.py` | No key needed; outbound HTTPS | Current weather + 7-day daily forecast. Must never be used for 6-month daily weather claims. |
| **Open-Meteo Historical Archive** (`archive-api.open-meteo.com/v1/archive`) | Missing (adding in Phase 1) | No key needed; outbound HTTPS | Historical daily rain, temp min/max/mean, humidity, wind, solar radiation, ET0, soil moisture. |
| **Regional Soil Surveys** (`soil_survey.json`) | Present for 11 districts (incl. Palakkad 6 taluks) | Local JSON maintained per district | Covers KAU soil types, pH, N/P/K, OC, water table depth, suitable crops. |
| **Cultivation Cost Benchmarks** (`crop_costs_template.csv`, PPAC, mFMS, Labour) | Schema ready; CSV empty; scripts use static lists | Needs verified official datasets / Department of Agriculture Kerala data | Must never invent costs or mark static Python lists as live parsed values. |

---

## 7. Proposed Modules & Architecture Changes

We will extend the existing FastAPI service under `backend/app/intelligence/` without breaking any existing routes or Flutter API contracts:

```text
backend/app/intelligence/
├── __init__.py
├── constants.py                    # DataQuality, ValidationStatus, unit conversions, normalization maps
├── processing/
│   ├── validator.py                # Schema, bounds, consistency, IQR & MAD outlier flagging
│   └── normalizer.py               # Commodity/district/unit normalization & deterministic dedupe keys
└── ingestion/
    ├── market_ingestor.py          # Retries, rate-limit backoff, raw archival, append-only DB storage
    ├── weather_ingestor.py         # Open-Meteo archive & short-range weather ingestion
    ├── cost_ingestor.py            # Append-oriented verified cost record ingestion
    └── scheduler.py                # Independent scheduled jobs A-D + asyncio runner + run tracking
```

---

## 8. Dependencies Analysis

- **Phase 1:** Uses existing dependencies (`fastapi`, `sqlalchemy`, `alembic`, `httpx`, `pydantic-settings`, `numpy`, `pytest`) + Python stdlib (`asyncio`, `hashlib`, `statistics`). No new external dependencies required for Phase 1.
- **Future Phases (Documented for Approval Later):**
  - Phase 2 (Forecasting): `scikit-learn`, `statsmodels`, optionally `xgboost` or `lightgbm`.
  - Phase 7 (Federated Learning): `flwr` (Flower).

---

## 9. Deployment Hosting Consideration (`render.yaml`)

On Render Free plan (`agry-key-api`), the web service sleeps after 15 minutes of inactivity and runs a single process (`WEB_CONCURRENCY=1`). Therefore:
- An in-process scheduler (`ENABLE_BACKGROUND_SCHEDULER=True`) works in development or always-on instances, **but cannot be relied upon alone on Render Free tier**.
- All ingestion jobs must therefore also be exposed as idempotent CLI commands (`python -m app.cli ingest-market`, `ingest-weather`, `ingest-costs`, `run-ingestion-cycle`) so a Render Cron Job or dedicated worker process can execute them reliably on schedule.

---

## 10. 9-Phase Implementation Roadmap

1. **Phase 1 (Current):** Repository audit, data reliability, validation (IQR/MAD), historical preservation, freshness labels (`LIVE`/`HISTORICAL`/`ESTIMATED`/`FARMER_PROVIDED`/`STALE`/`UNAVAILABLE`), scheduled jobs & CLI, ingestion tests.
2. **Phase 2:** Historical market aggregation (daily/weekly/monthly), lag/rolling features, naive/seasonal-naive/ETS/SARIMA/ML baselines, walk-forward validation, harvest-date price forecasting, prediction intervals, model registry.
3. **Phase 3:** Curated Crop Catalogue (Palakkad priority: Paddy, Coconut, Banana Nendran, etc.), automated candidate generation with hard agronomic constraints, crop-specific yield + seasonal climate risk estimation.
4. **Phase 4:** Granular 18-category cultivation cost calculator, revenue/profit/break-even/ROI, best/expected/worst scenario analysis, CVaR risk-adjusted ranking.
5. **Phase 5:** Anonymous farmer planting intent registry, aggregate regional planned supply, empirical supply-pressure modeling, privacy aggregation thresholds.
6. **Phase 6:** Unified recommendation engine combining Phases 2–5, verifier checks, structured LLM explanation wrapper.
7. **Phase 7:** Flower (`flwr`) simulated clients, FedAvg training/evaluation on private yield & cost records, privacy & non-IID testing.
8. **Phase 8:** Full Flutter integration on `CropAdvisoryScreen`, `MarketScreen`, `WeatherScreen` with data quality badges, uncertainty intervals, and refresh/offline handling.
9. **Phase 9:** End-to-end integration tests, scientific backtesting reports, and complete system documentation.

