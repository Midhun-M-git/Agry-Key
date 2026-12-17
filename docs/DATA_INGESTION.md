# Agry-Key Data Ingestion & Validation Specification (Phase 1)

## 1. What the Module Does
`backend/app/intelligence/` provides an automated, idempotent, fail-closed data ingestion, validation, normalization, and quality-reporting pipeline for market prices, weather observations, and cultivation costs.

## 2. Why It Is Needed
Before Phase 1:
- `ingest_mandi_prices.py` overwrote existing rows in `market_price_trends`, erasing historical price curves.
- Fallback archival prices omitted `fetched_at` and were tagged `is_fresh: True` by `DataFetcherService`.
- There was no outlier detection, raw payload archival, weather archive ingestion, or ingestion run telemetry.

## 3. Architecture & Data Flow
1. **Extract (Raw Fetch & Paginated Checkpoints):**
   - `market_ingestor.py` + `agmarknet_fetcher.py`: Fetches paginated slices from `data.gov.in` (`fetch_page`) with timeouts, retries, HTTP 429 `Retry-After` backoff, HTTP 5xx recovery, and strict secret redaction; archives raw JSON (`resource_id` tagged) to `market_price_raw_records` and commits `ingestion_checkpoints` per page for safe resumption after interruption.
   - `weather_ingestor.py`: Fetches Open-Meteo Historical Archive daily variables + short-range forecast.
   - `cost_ingestor.py`: Loads verified CSV/feed cost items with strict `effective_date` and unit preservation.
2. **Validate (`processing/validator.py`):**
   - Schema completeness (`commodity_name`, `mandi_name`/`market`, `modal_price`, `price_unit`, `observation_date`, `fetched_at`).
   - Domain limits (`modal_price > 0`, `min_price <= modal_price <= max_price`, valid mass/count units, humidity `0..100`, rainfall `>= 0`, `temp_min <= temp_mean <= temp_max`).
   - Statistical outlier detection on historical distribution (for $n \ge 5$):
     - **IQR Method:** $IQR = Q_3 - Q_1$; flag if $x < Q_1 - 1.5 \cdot IQR$ or $x > Q_3 + 1.5 \cdot IQR$.
     - **MAD Method:** $\text{MAD} = \text{median}(|x_i - \tilde{x}|)$; modified Z-score $M_i = \frac{0.6745 (x_i - \tilde{x})}{\text{MAD}}$; flag if $|M_i| > 3.5$.
   - Suspicious market spikes are marked `validation_status = "FLAGGED"` rather than deleted, preserving real market shocks for review.
3. **Normalize & Deduplicate (`processing/normalizer.py`):**
   - Normalizes commodity aliases (e.g., `Paddy(Dhan)(Common)` $\rightarrow$ `Paddy (Dhan) Common`), district names (`Palakkad District` $\rightarrow$ `Palakkad`), and dates (`YYYY-MM-DD`).
   - Computes canonical uniqueness key:
     $$\text{dedupe\_key} = \text{SHA256}(\text{source} \mid \text{commodity} \mid \text{market} \mid \text{variety} \mid \text{grade} \mid \text{observation\_date})$$
   - Assigns truthful `DataQuality`: `LIVE`, `HISTORICAL`, `ESTIMATED`, `FARMER_PROVIDED`, `STALE`, or `UNAVAILABLE`.
4. **Append-Oriented Storage & Reporting:**
   - Commits new historical records idempotently (skipping duplicates on `dedupe_key` rather than overwriting previous dates).
   - Writes execution metrics to `ingestion_runs` and dataset summaries to `data_quality_reports`.

## 4. API & CLI Integration
- **CLI (`python -m app.cli`):** `test-data-gov`, `fetch-data-gov-sample`, `ingest-data-gov`, `ingestion-status`, `ingest-market`, `ingest-weather`, `ingest-costs`, `run-ingestion-cycle`, `data-quality-status`.
- **FastAPI Endpoints:**
  - `GET /api/v1/market/prices` (latest snapshot per commodity/mandi with `data_quality`, `validation_status`, `is_live`, `is_fresh`, `fetched_at`, `observation_date`).
  - `GET /api/v1/market/history` (chronological non-rejected historical series).
  - `GET /api/v1/weather/history` (stored daily historical weather observations).
  - `GET /api/v1/data-quality/status` (recent ingestion runs and dataset quality summary).

## 5. Test Cases Covered
- Valid `data.gov.in` response ingestion & normalization.
- Empty API response handling without fabrication.
- Missing `fetched_at` / required field handling.
- Negative price, inverted `min > modal > max`, and invalid unit rejection.
- Duplicate record idempotency (second run skips duplicate `dedupe_key`).
- API timeout and HTTP 429 rate-limit retry behavior.
- Fallback data strictly marked non-live (`is_live=False`, `is_fresh=False`, `data_quality="STALE"` or `"HISTORICAL"`).
- Historical multi-date record preservation (day 2 append does NOT overwrite day 1).
- IQR / MAD outlier flagging without deletion.
- Open-Meteo historical weather ingestion and invalid measurement validation.

## 6. M6.7 Operational Verification

- `DataIngestionScheduler.run_market_job()` and the market phase of `run_training_cycle()` pass `resume=True` to paginated market ingestion. A page is committed with its next offset, so an interrupted or max-pages-limited run resumes there; after the checkpoint reaches `COMPLETED`, the next scheduled run starts a fresh pass at offset zero. Record deduplication keeps that pass idempotent. The independent data.gov.in client retries transient HTTP failures with bounded backoff. The CLI supports `--no-resume` and `--reset-checkpoint` for an intentional restart.
- `DataIngestionScheduler.run_full_cycle()` isolates and continues through its top-level jobs, then returns `PARTIAL` if any nested result reports `FAILED`/`PARTIAL` or a positive `failed` counter. `failed_steps` names the affected top-level jobs; nested district results remain in each job's payload. Optional `SKIPPED` results do not count as failures, while lock contention skips the whole cycle with a `SKIPPED` result.
- The dedicated `run_training_cycle()` has its own completion predicate: it returns `COMPLETED` only when history is `SUCCESS`/`SKIPPED`, at least one market district is configured and all configured districts succeed, matured-forecast evaluation is not `FAILED`, and learning has no truthy `failed` count. Otherwise it returns `PARTIAL`; it still attempts learning/evaluation against existing data after a market-ingestion error.
- The stale-market job transitions `LIVE` observations older than `MARKET_STALE_HOURS` (default 48) to `STALE` and clears `is_live`; rows with recent fetch timestamps remain live.
- `GET /api/v1/data-quality/status` reports `record_counts_by_quality` and `live_records` for each dataset in addition to total/validated/flagged/rejected counts, missing-field percentages, provenance, and earliest/latest observation dates. Ingestion error text is redacted before it is returned.
- For an operational acceptance run, retain the cycle JSON, run IDs, checkpoint offsets/status, and staging/Supabase table counts and date ranges. Compare duplicate and missing-value rates against the imported source. Unit tests and seeded fixtures do not establish that production sources or Supabase contain the required real records.

