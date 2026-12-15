# Daily price training

The worker updates district price history in the application database. It uses CPU time and makes no language model calls. Farmer harvest observations remain separate by farmer, plot and crop. The worker does not retrain Cloudflare, infer a farm's water supply or fill missing costs.

## Check the connected database

Run from the backend directory with the application environment loaded.

```sh
python scripts/run_daily_ingestion.py --mode readiness --districts Thrissur,Ernakulam,Palakkad
```

This reads counts without changing records. The longest series counts distinct months for one commodity and unit. A price series needs at least 24 observed months and no more than 20% missing months before evaluation. Several quotes on one day still count as one observed month. Passing this check only qualifies a series for testing.

## Run and schedule

1. Use the existing application PostgreSQL database. Check its storage allowance and connectivity from the worker. For historical imports, set `MARKET_HISTORY_CSV_PATH` on a trusted machine to an authentic AGMARKNET export with dates, district, commodity, market, unit and prices. Verify provenance before importing. Historical records remain historical.
2. Run `python scripts/run_daily_ingestion.py --mode learn --districts Thrissur,Ernakulam,Palakkad` on that machine. This writes observations and evaluation results. Remove the path after the initial import. The worker reports failed and partial runs with a nonzero exit status.
3. After the workflow is deployed to the default branch, use GitHub Actions repository secrets for `DATABASE_URL`, `DATA_GOV_IN_API_KEY`, `SECRET_KEY` and `TWILIO_VERIFY_SERVICE_SID`. The last two are required by current production startup settings. Keep credentials out of files, chat and workflow inputs. Use a dedicated worker secret for `SECRET_KEY`. Check the workflow's compute and database quotas before enabling it.
4. Run the workflow manually in `readiness` mode, then `learn`. Set the repository variable `ENABLE_DAILY_TRAINING` to `true` to opt into the daily 20:17 IST schedule. Set `PRIORITY_DISTRICTS` to override the default three districts. Leave the Render background scheduler off to avoid overlapping workers. Set the GitHub variable to `false` to stop scheduled runs.

## Review before use

The worker updates live daily summaries, evaluates at most eight changed series and horizon combinations per run, and checks stored forecasts against actuals. It stores version metadata, hashes and walk-forward errors in `forecast_model_versions`. The serving code fits the approved algorithm against eligible history when generating forecasts.

Review the IDs in `learning.review_ids` against the database. Check the district, crop, market, price unit, horizon, validation folds, error versus baseline, and recent performance. From a trusted backend shell, publish only a reviewed candidate with `python scripts/run_daily_ingestion.py --mode publish --reviewed-version ID`. This archives the previous version for the same scope. Failed or stale candidates are refused. No scheduled job can select the publication mode.

A promoted price model alone cannot authorize profit advice. The decision engine separately checks local growing conditions, sowing window, validated yield, current market and fuel evidence, cost coverage and positive expected returns.
