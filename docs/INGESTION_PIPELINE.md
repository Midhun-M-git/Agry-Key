# Daily ingestion operations

Run commands from backend/ with requirements.txt installed. Keep credentials in the deployment secret store or local .env. For a fresh database run python -m alembic upgrade head before any worker.

## Schedule one worker

The existing .github/workflows/daily-ingestion.yml runs at 14:47 UTC (20:17 IST). Configure the repository secrets DATABASE_URL, SECRET_KEY, DATA_GOV_IN_API_KEY and TWILIO_VERIFY_SERVICE_SID for the production settings. Set CORS_ORIGINS for the deployment. Set PRIORITY_DISTRICTS to the desired comma-separated districts including Coimbatore. Dispatch daily manually once and inspect the log, then set repository variable ENABLE_DAILY_TRAINING=true to enable scheduled runs on the default branch. Subscribe to failed workflow notifications. The daily command is equivalent to

    python scripts/run_daily_ingestion.py --mode daily --dry-run
    python scripts/run_daily_ingestion.py --mode daily

GitHub-hosted runners do not inherit local files. For private exports, stage them from secured storage in a step before the worker and set DATA_DIR to that directory in the worker environment. Never commit datasets or secrets.

Alternatively run a single persistent API process with ENABLE_BACKGROUND_SCHEDULER=true. It waits WEATHER_INGESTION_INTERVAL_MINUTES (minimum 15) between cycles. RUN_INGESTION_ON_STARTUP=true independently queues one cycle at boot. Both default false. Each process has its own lock, so avoid multiple schedulers or overlapping cron runs.

## Inputs and coverage

Use UTF-8 CSV with headers. CLI paths override explicit environment paths, which override conventional filenames in DATA_DIR. Missing inputs are SKIPPED. Cost and production jobs report fetched, inserted, skipped_duplicate, flagged and rejected. Replays keep existing evidence on duplicate keys. Review source corrections separately before replacing evidence.

- market_history.csv (MARKET_HISTORY_CSV_PATH or --market-csv) takes AGMARKNET daily rows with state,district,market,commodity,arrival_date,modal_price,min_price,max_price,price_unit. Use YYYY-MM-DD dates and consistent units such as quintal. Optional official_source defaults to AGMARKNET Historical Export. Archive import covers every district in the file.
- cultivation_costs.csv (CULTIVATION_COST_CSV_PATH or --cost-csv) takes state,district,crop,cost_category,amount,unit,effective_date,source. Use INR/acre or INR/hectare, nonnegative amounts and ISO dates. Optional season, effective_from, effective_to and fetched_at limit applicability or record collection time. Without fetched_at the importer records import time. Provide verified active evidence for every applicable category in app/services/cultivation_cost_service.py for COMPLETE_COSTS. Never infer zero from a blank.
- crop_production.csv (CROP_PRODUCTION_CSV_PATH or --production-csv) takes state,district,crop_name,season,agricultural_year,cultivated_area_ha,production_tonnes,publication_date,official_source. Use official DES/UPAg releases, explicit ANNUAL for annual data, positive hectares, nonnegative tonnes and ISO publication dates. Optional reported_yield_t_ha is checked against tonnes divided by hectares. Financial data_provenance.observed_yield reports the latest valid published matching season and geography, separately from the forecast. Test fixtures are only for isolated tests.

    python scripts/run_daily_ingestion.py --mode backfill --districts Coimbatore
    python scripts/run_daily_ingestion.py --mode readiness --districts Coimbatore

Without an archive backfill uses the resumable district feed on data.gov.in using DATA_GOV_IN_API_KEY and DATA_GOV_IN_MAX_PAGES. Repeat to resume interrupted pagination. Completed feeds restart at page zero. Check the earliest and latest dates in market results because the resource may only expose recent prices. --days-back controls weather only. If readiness is insufficient, repeat backfill with --market-csv pointing to an official archive containing at least 24 distinct observed months per commodity and unit with at most 20% missing months. Check ready_series and longest_observed_months before training. Readiness does not imply promotion.

## Alerts

Route JSON log events named ingestion_cycle at ERROR level to operations. Daily exits 1 for failed or partial steps, forecast_drift (sufficient evidence and MAPE above 25%), or stale_market. A completed ingestion can still raise an alert. Optional skips alone exit 0.

Inspect failed_steps and district results, repair the source or configuration, then replay. For drift, review matured forecasts and validation before publishing. MARKET_STALE_HOURS defaults to 48 since fetch. The trading date must also fall within that window by Indian calendar day. MARKET_STALE_ALERT_COUNT now counts priority districts without any eligible live quote and defaults to 1. Check districts_missing_current_prices for the affected feeds. Historical inventory remains visible in stale_market_records. Individual crop quotes still require their own freshness checks.

The daily GitHub worker enables FETCH_KERALA_EARAS. Without a production CSV it retrieves Kerala DES dataset 28, checks the publication edition and reconciles reported yields with production and area. Repeat imports skip existing district, crop, season, year and source keys. Corrected historical releases require explicit review. These annual observations support planning and do not establish a seasonal plot forecast.

Use the manual yields workflow mode to refresh the Kerala series alone. The evaluate mode trains candidates using stored observations without fetching the feeds again. Price changes, period completion and weather changes trigger re-evaluation. Only candidates with at least six matched evaluation periods and a passing gate enter the review list. Publication remains a separate decision.

For a selected plot the planning scenario can lower its district yield reference using the farmer's confirmed harvests. The conservative defaults require three observations at least 60 days apart, within five years, with the latest within two years and mean absolute prediction error at most 30% of mean yield. These are screening assumptions. Field accuracy still needs independent measurement.
