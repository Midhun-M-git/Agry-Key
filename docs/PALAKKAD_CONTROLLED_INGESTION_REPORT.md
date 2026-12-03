# Agry-Key — Kerala / Palakkad Data Normalization and Controlled Mandi Ingestion Report

**Date:** December 3, 2026  
**Branch:** `version-2-trial`  
**Scope:** Local development database (`sqlite:///./agry_key.db`) only — zero production writes, zero `.env` edits, zero Flutter edits, zero Phase 3 changes.

---

## 1. Repository & Environment Verification

- **Alembic revision:** `d2aca55c32fa (head)` (no new migrations created).
- **Runtime configuration (`Settings`):**
  - `ENVIRONMENT`: `development`
  - `is_deployed`: `False`
  - `DATABASE_URL`: `sqlite:///./agry_key.db`
  - `DATA_GOV_IN_API_KEY`: configured in `backend/.env` (redacted; never logged or exposed)
  - `DATA_GOV_IN_RESOURCE_ID`: `9ef84268-d588-465a-a308-a864a43d0070`
- **Pre-ingestion local database state:**
  - `market_price_trends`: `0` rows
  - `market_price_raw_records`: `0` rows

---

## 2. Exact Source-Name Normalization Changes

Exact dictionary mappings (no broad fuzzy matching) were added so upstream source spellings normalize cleanly in canonical storage while preserving unrelated location names:

- **[constants.py](file:///d:/Agry-key/backend/app/intelligence/constants.py):**
  - `STATE_EXACT_ALIASES = {"keralam": "Kerala"}`
  - `DISTRICT_EXACT_ALIASES = {"palakad": "Palakkad"}`
  - `SOURCE_STATE_QUERY_MAP = {"kerala": "Keralam", "keralam": "Keralam"}`
  - `SOURCE_DISTRICT_QUERY_MAP = {"palakkad": "Palakad", "palakad": "Palakad"}`
- **[normalizer.py](file:///d:/Agry-key/backend/app/intelligence/processing/normalizer.py):**
  - `normalize_state_name` and `normalize_district_name` collapse whitespace, strip trailing `"district"` (for districts), apply exact lowercase lookup against `STATE_EXACT_ALIASES` / `DISTRICT_EXACT_ALIASES`, and pass all other names through `.title()` unchanged.
  - Raw source payloads stored in `market_price_raw_records` preserve original `"Keralam"` and `"Palakad"` strings verbatim.

---

## 3. Exact `.keyword` API Filter Mapping

- **[agmarknet_fetcher.py](file:///d:/Agry-key/backend/app/services/agmarknet_fetcher.py):**
  - Updated `AgmarknetFetcher.fetch_page(..., exact_filters: bool = True)` to emit:
    - `filters[state.keyword]` (mapped via `SOURCE_STATE_QUERY_MAP`, e.g., `Kerala` -> `Keralam`)
    - `filters[district.keyword]` (mapped via `SOURCE_DISTRICT_QUERY_MAP`, e.g., `Palakkad` -> `Palakad`)
    - `filters[arrival_date.keyword]`
  - Keeps `exact_filters=False` available for fallback to un-suffixed filter keys when needed.

---

## 4. Dry-Run Verification (Read-Only)

- Added `MarketIngestor.dry_run_data_gov(...)` in [market_ingestor.py](file:///d:/Agry-key/backend/app/intelligence/ingestion/market_ingestor.py) and `--dry-run` / `--local-only` flags to `ingest-data-gov` in [cli.py](file:///d:/Agry-key/backend/app/cli.py).
- `--local-only` refuses execution with exit code 1 if `settings.is_deployed` is true or `DATABASE_URL` does not start with `sqlite`.
- **Live dry-run command:**
  ```powershell
  cd backend; .\.venv\Scripts\python.exe -m app.cli ingest-data-gov --state Kerala --district Palakkad --limit 100 --max-pages 2 --dry-run --local-only
  ```
- **Dry-run result (exit code 0, zero DB writes):**
  - `status`: `ok`, `dry_run`: `true`
  - `api_total`: `38`, `pages_scanned`: `1`, `records_fetched`: `38`
  - `valid`: `38`, `flagged`: `0`, `rejected`: `0`, `duplicates`: `0`, `would_insert`: `38`
  - `all_records_accounted_for`: `true`
  - `earliest_observation_date`: `2026-12-03`, `latest_observation_date`: `2026-12-03`

---

## 5. Controlled Local Ingestion Execution

- **Command executed:**
  ```powershell
  cd backend; .\.venv\Scripts\python.exe -m app.cli ingest-data-gov --state Kerala --district Palakkad --limit 100 --max-pages 2 --local-only
  ```
- **Ingestion runs recorded in local SQLite (`ingestion_runs`):**
  - `run_id = 1`: failed cleanly during offline sandbox attempt (`[Errno 11001] getaddrinfo failed`), `fetched=0`, `inserted=0`.
  - `run_id = 2` (live execution):
    - `status`: `SUCCESS`
    - `pages_processed`: `1`
    - `fetched`: `38`
    - `inserted`: `38`
    - `skipped_duplicate`: `0`
    - `flagged`: `0`
    - `rejected`: `0`
    - `earliest_observation_date`: `2026-12-03`
    - `latest_observation_date`: `2026-12-03`

---

## 6. Local Database, Deduplication & API Endpoint Verification

### 6.1 Idempotency & Deduplication Check
- Re-running the identical `--local-only` command produced `run_id = 3`:
  - `status`: `SUCCESS`
  - `pages_processed`: `1`
  - `fetched`: `38`
  - `inserted`: `0`
  - `skipped_duplicate`: `38`
  - `flagged`: `0`
  - `rejected`: `0`

### 6.2 SQLite Verification (`agry_key.db`)
- `market_price_trends` row count: **38** (only Palakkad; 6,879 all-India rows were NOT ingested).
- `market_price_raw_records` row count: **38**.
- `data_quality_reports` row count: **2**.
- Canonical fields across all 38 `market_price_trends` rows:
  - `state = "Kerala"` (38/38)
  - `district = "Palakkad"` (38/38)
  - `observation_date = 2026-12-03` (38/38)
  - `validation_status = "VALID"` (38/38)
  - `data_quality = "LIVE"` (38/38)
  - `price_unit = "quintal"` (38/38)
  - `price_nulls` (`min_price`, `modal_price`, `max_price`): `0`
- Raw payload preservation across all 38 `market_price_raw_records` rows:
  - `raw_payload["state"] == "Keralam"` (38/38)
  - `raw_payload["district"] == "Palakad"` (38/38)
- Mandis & commodity coverage:
  - `distinct_mandis` (3): `Kollengode Market` (36 rows), `Alenellur VFPCK Market` (1 row, whitespace normalized from `"Alenellur  VFPCK Market"`), `Agali VFPCK Market` (1 row).
  - `distinct_commodities`: `33` (note: pre-existing `COMMODITY_ALIASES` mapped `"Tapioca"` -> `"Cassava / Tapioca"` and `"Ginger(Green)"` -> `"Ginger (Green)"`; all varieties, grades, and price values are preserved intact).
- Historical record preservation:
  - Local SQLite held 0 prior records before `run_id = 2`. Automated integration test coverage verifies that earlier historical `observation_date` rows remain untouched alongside newer ingestions and deduplication passes.

### 6.3 FastAPI Endpoint Verification
- `GET /api/v1/market/prices?district=Palakkad` -> HTTP **200**, returned **38** valid LIVE quintal records with canonical `state="Kerala"`, `district="Palakkad"`, `observation_date="2026-12-03"`.
- `GET /api/v1/market/history?crop=Banana&district=Palakkad` -> HTTP **200**, `status="available"`, `crop="Banana"`, `count=5` across Kollengode, Alenellur VFPCK, and Agali VFPCK markets (`Nendra Bale`, `Poovan`, `Palayamthodan`).
- `GET /api/v1/data-quality/status` -> HTTP **200**, `market_coverage={"distinct_commodities": 33, "distinct_districts": 1, "distinct_mandis": 3}`, `datasets.market_prices.data_quality="LIVE"`, `checkpoints[0].last_status="COMPLETED"`, `secret_exposed=false`.

---

## 7. Automated Tests & Suite Results

- Added 3 tests in [test_phase25_data_gov_in.py](file:///d:/Agry-key/backend/tests/test_phase25_data_gov_in.py):
  1. `test_exact_kerala_palakkad_normalization_without_fuzzy_drift` — verifies exact aliases (`Keralam` -> `Kerala`, `Palakad` -> `Palakkad`, `Palakkad District` -> `Palakkad`) and rejects partial/unrelated drift (`Keral`, `Palak`, `Tamil Nadu`, `Thrissur`, `Ernakulam`).
  2. `test_data_gov_fetcher_uses_exact_keyword_query_mapping` — verifies outbound params emit `filters[state.keyword]="Keralam"`, `filters[district.keyword]="Palakad"`, and `filters[arrival_date.keyword]`.
  3. `test_dry_run_and_controlled_palakkad_ingestion_dedup_and_history_preservation` — verifies zero DB writes during dry-run, canonical vs raw payload preservation, duplicate rejection on repeat runs, and preservation of earlier historical date records.
- **Full backend pytest result:**
  - Command: `.\backend\.venv\Scripts\pytest.exe backend/tests/`
  - Outcome: **117 passed, 2 warnings in 11.61s** (0 failed, 0 skipped; hermetic temporary SQLite DB via `conftest.py`).
- **Alembic check:** `d2aca55c32fa (head)`.

---

## 8. Official AGMARKNET Historical Data Source Investigation (No Data Imported)

1. **`data.gov.in` OGD Resource `9ef84268-d588-465a-a308-a864a43d0070` ("Current Daily Price of Various Commodities from Various Markets"):**
   - Serves current-day/active-cycle wholesale mandi snapshots (`min_price`, `modal_price`, `max_price` in `Rs./Quintal`), not multi-year historical lookbacks within this resource ID.
   - Multi-day history via this endpoint requires either scheduled daily polling/accumulation or querying distinct catalog archive resources published on `data.gov.in` under the Agriculture sector.
2. **Official AGMARKNET Portal (`agmarknet.gov.in`):**
   - Exposes multi-year historical *Commodity-Wise, Market-Wise Daily Report* and *Date Wise Prices For Specified Commodity* under Reports, filterable by State (`Kerala` / `Keralam`), District (`Palakkad` / `Palakad`), Market, Commodity, and Date Range, with portal export (Excel/CSV) in `Rs./Quintal`.
3. **CEDA Ashoka University Agmarknet Archive (`ceda.ashoka.edu.in`):**
   - Publishes cleaned, temporally/spatially standardized historical Agmarknet wholesale price and arrivals datasets mapped to Census 2011 district boundaries via portal and API, intended for **research, policy, journalism, and non-commercial educational use** with mandatory attribution to CEDA and AGMARKNET/Government of India.
4. **Kerala Department of Economics & Statistics (`ecostat.kerala.gov.in`):**
   - Publishes official district-level Kerala agricultural commodity market price bulletins and consumer price indices (including Palakkad coverage). Governed by Government of Kerala / Crown-State copyright protections: analytical use and extracts require explicit DES Kerala attribution, while commercial mass-scraping or bulk structural database redistribution without permission is restricted.

---

## 9. Safety & Scope Compliance Summary

- [x] `backend/.env` untouched; zero API keys printed or exposed.
- [x] Zero Frontend / Flutter files modified.
- [x] Zero production database writes; ingestion restricted to local `agry_key.db` via `--local-only`.
- [x] Only the 38 Palakkad records (`2026-12-03`) ingested; all-India 6,879 records excluded.
- [x] Zero historical data fabricated or unverified external archives imported.
- [x] No Phase 2 forecasting model promoted and Phase 3 not started.

