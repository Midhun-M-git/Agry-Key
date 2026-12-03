# Agry-Key Official data.gov.in API Integration Guide (Phase 2.5)

## 1. Overview
This guide explains how to configure, verify, ingest, monitor, and backtest real Indian agricultural market price data from **data.gov.in** (AGMARKNET Variety-wise Daily Market Prices) using Agry-Key's resumable Phase 2.5 pipeline.

## 2. Obtaining & Configuring Credentials

1. Register at `https://data.gov.in` and generate your API key from your developer dashboard.
2. Identify the dataset Resource ID (for Variety-wise Daily Market Prices Data of Commodity, the resource ID is `9ef84268-d588-465a-a308-a864a43d0070`; you may also set any compatible AGMARKNET resource ID).
3. Add the credentials **locally only** in `backend/.env` (never commit `.env` or paste keys into source code/chat/Flutter):

```env
DATA_GOV_IN_API_KEY="your-local-data-gov-in-api-key"
DATA_GOV_IN_RESOURCE_ID="9ef84268-d588-465a-a308-a864a43d0070"
DATA_GOV_IN_BASE_URL="https://api.data.gov.in/resource"
DATA_GOV_IN_PAGE_SIZE=100
DATA_GOV_IN_MAX_PAGES=25
```

> [!IMPORTANT]
> If `DATA_GOV_IN_API_KEY` is blank or missing, Agry-Key safely skips live ingestion with `status: "SKIPPED"` rather than failing startup or inventing mock prices.

## 3. Testing Connectivity & Discovering Response Fields (PowerShell)

Run the built-in connectivity check (uses `limit=10`, `offset=0` and scrubs any key from logs/errors):

```powershell
cd backend
.\.venv\Scripts\python.exe -m app.cli test-data-gov --state Kerala --district Palakkad --limit 10
```

Inspect a normalized sample and the raw field keys returned by your resource:

```powershell
.\.venv\Scripts\python.exe -m app.cli fetch-data-gov-sample --state Kerala --district Palakkad --limit 10
```

Supported field aliases handled by `AgmarknetMarketPriceAdapter`:
- Commodity: `commodity`, `Commodity`, `commodity_name`, `Commodity_Name`
- Variety / Grade: `variety`/`Variety`, `grade`/`Grade`
- Geography: `state`/`State`, `district`/`District`, `market`/`Market`/`mandi_name`/`mandi`
- Date: `arrival_date`, `Arrival_Date`, `price_date`, `observation_date`, `Reported_Date`
- Prices: `modal_price`/`Modal_Price`/`Modal_x0020_Price`, `min_price`/`Min_Price`/`Min_x0020_Price`, `max_price`/`Max_Price`/`Max_x0020_Price`
- Arrivals & Unit: `arrival_quantity`/`arrivals_in_qtl`/`Arrivals`, `price_unit`/`unit`

## 4. Resumable Paginated Ingestion

Run full paginated ingestion for Palakkad / Kerala (or nationwide by omitting `--state` / `--district`):

```powershell
.\.venv\Scripts\python.exe -m app.cli ingest-data-gov --state Kerala --district Palakkad --limit 100 --max-pages 25
```

### How Pagination & Checkpoints Work
- Requests `offset=0, limit=100`, inspects `total` and `count` in the JSON payload, advances `offset += len(records)`, and sleeps `DATA_GOV_IN_RATE_LIMIT_DELAY_SECONDS` between pages.
- Commits each page incrementally and updates `ingestion_checkpoints` (`next_offset`, `pages_processed`, `earliest_observation_date`, `latest_observation_date`, `last_status`).
- If interrupted by a network error, HTTP 429, or 5xx on page $k$, re-running `ingest-data-gov` automatically resumes from the checkpointed `next_offset` without duplicating pages $0 \dots k-1$.
- Pass `--reset-checkpoint` or `--no-resume` to restart from `offset=0`.
- Raw payloads are preserved in `market_price_raw_records` (`resource_id` tagged); normalized observations are appended idempotently into `market_price_trends` via deterministic `SHA-256` `dedupe_key`.

### Known API Limitations
- Depending on the dataset on `data.gov.in`, the endpoint may serve only recent daily snapshots rather than multi-year history, and rate-limits unthrottled callers (HTTP 429).
- Historical arrival dates returned by the API are classified as `HISTORICAL` (not `LIVE`) unless within the live freshness window (`MARKET_STALE_HOURS`).
- Units are never blindly converted unless unit metadata supports mass normalization (`quintal` / `kg` / `tonne`).

## 5. Inspecting Data Quality & Coverage

```powershell
.\.venv\Scripts\python.exe -m app.cli ingestion-status
```

Or query the FastAPI monitoring endpoint (secrets are never exposed):

```text
GET /api/v1/data-quality/status
```

This reports:
- `source_configuration` (`data_gov_in_configured`, `data_gov_in_resource_id`, `last_successful_ingestion_at`, adapter registry)
- `market_coverage` (`distinct_commodities`, `distinct_districts`, `distinct_mandis`)
- `datasets.market_prices` (`total_records`, `valid_records`, `flagged_records`, `rejected_records`, `earliest_observation_date`, `latest_observation_date`)
- `checkpoints` & `recent_ingestion_runs`

## 6. Running Phase 2 Backtesting Against Ingested Observations

Once sufficient historical months/weeks are present in `market_price_trends`:

```powershell
.\.venv\Scripts\python.exe -m app.cli backtest-prices --commodity "Paddy (Dhan) Common" --district Palakkad --frequency monthly --horizon 6
```

Models evaluated remain `VALIDATED` or `REJECTED` in `forecast_model_versions` (never auto-promoted), keeping `GET /api/v1/market/forecast` fail-closed (`unavailable`) until explicit promotion review.

