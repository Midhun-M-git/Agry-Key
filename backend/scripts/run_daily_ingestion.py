"""Standalone CLI worker for M6.7 daily ingestion and historical backfill.

Suitable for Render Cron Jobs or GitHub Actions scheduled workflows.
Production scheduling remains disabled by default unless explicitly invoked.
"""

import argparse
from datetime import date, timedelta
import json
import os
import sys
from zoneinfo import ZoneInfo

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.config import settings
from app.core.database import SessionLocal
from app.intelligence.ingestion.scheduler import ingestion_scheduler
from app.intelligence.ingestion.weather_ingestor import weather_ingestor

IST_TZ = ZoneInfo("Asia/Kolkata")


def cycle_failed(summary):
    return bool(
        summary.get("failed_steps") or summary.get("alerts")
        or ingestion_scheduler._result_contains_failure(summary)
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Agry-Key M6.7 Agricultural Knowledge Base Ingestion Worker")
    parser.add_argument("--mode", choices=["daily", "backfill", "learn", "evaluate", "readiness", "publish"], default="daily")
    parser.add_argument("--reviewed-version", type=int, help="Validated price model ID for manual publication")
    parser.add_argument("--districts", type=str, default=None, help="Comma-separated priority districts")
    parser.add_argument("--days-back", type=int, default=30, help="Lookback days for weather backfill mode")
    parser.add_argument("--market-csv", type=str, default=None, help="Path to AGMARKNET market CSV export")
    parser.add_argument("--fuel-csv", type=str, default=None)
    parser.add_argument("--production-csv", type=str, default=None)
    parser.add_argument("--cost-csv", type=str, default=None)
    parser.add_argument("--dry-run", action="store_true", help="Print plan without writing to database")
    args = parser.parse_args()
    if (args.mode == "publish") != (args.reviewed_version is not None):
        parser.error("Use --mode publish and --reviewed-version together.")

    if args.districts:
        os.environ["PRIORITY_DISTRICTS"] = args.districts
        settings.PRIORITY_DISTRICTS = args.districts
    if args.market_csv:
        os.environ["MARKET_HISTORY_CSV_PATH"] = args.market_csv
        settings.MARKET_HISTORY_CSV_PATH = args.market_csv

    if args.dry_run:
        print(
            json.dumps(
                {
                    "status": "DRY_RUN",
                    "mode": args.mode,
                    "operational_timezone": "Asia/Kolkata",
                    "districts": ingestion_scheduler._priority_districts(),
                    "days_back": args.days_back,
                },
                indent=2,
            )
        )
        return 0

    if args.mode == "publish":
        from app.intelligence.forecasting.learning import publish_reviewed_price_model
        with SessionLocal() as db:
            try:
                model = publish_reviewed_price_model(db, args.reviewed_version)
            except ValueError as exc:
                print(json.dumps({"status": "REJECTED", "detail": str(exc)}), file=sys.stderr)
                return 1
            print(json.dumps({"id": model.id, "status": model.deployment_status}))
        return 0

    if args.mode == "readiness":
        from app.intelligence.forecasting.learning import training_report
        with SessionLocal() as db:
            print(json.dumps(training_report(db, ingestion_scheduler._priority_districts()), indent=2))
        return 0

    if args.mode == "evaluate":
        result = ingestion_scheduler.run_learning_job()
        print(json.dumps(result, indent=2, default=str))
        return 1 if result.get("failed") else 0

    if args.mode == "learn":
        result = ingestion_scheduler.run_training_cycle()
        print(json.dumps(result, indent=2, default=str))
        return 0 if result["status"] == "COMPLETED" else 1

    if args.mode == "daily":
        summary = ingestion_scheduler.run_full_cycle(
            fuel_csv_path=args.fuel_csv,
            production_csv_path=args.production_csv,
            cost_csv_path=args.cost_csv,
        )
        print(json.dumps(summary, indent=2, default=str))
        return 1 if cycle_failed(summary) else 0

    # Backfill mode: resumable historical weather + market/soil/cost/fuel/production cycle
    from datetime import datetime

    end_dt = datetime.now(IST_TZ).date() - timedelta(days=1)
    start_dt = end_dt - timedelta(days=max(1, args.days_back))
    db = SessionLocal()
    weather_runs = []
    try:
        for district in ingestion_scheduler._priority_districts():
            runs = weather_ingestor.backfill_district_history(
                db,
                district=district,
                start_date=start_dt,
                end_date=end_dt,
            )
            total_inserted = sum(r.records_inserted for r in runs)
            status = "COMPLETED" if runs else "SKIPPED"
            if any(run.status in ("FAILED", "PARTIAL") for run in runs):
                status = "PARTIAL"
            weather_runs.append({"district": district, "status": status, "inserted": total_inserted, "runs": len(runs)})
    finally:
        db.close()

    cycle_summary = ingestion_scheduler.run_full_cycle(
        fuel_csv_path=args.fuel_csv,
        production_csv_path=args.production_csv,
        cost_csv_path=args.cost_csv,
    )
    from app.intelligence.forecasting.learning import training_report
    with SessionLocal() as db:
        coverage = training_report(db, ingestion_scheduler._priority_districts())
    failed = cycle_failed(cycle_summary) or ingestion_scheduler._result_contains_failure(weather_runs)
    print(
        json.dumps(
            {
                "status": "BACKFILL_PARTIAL" if failed else "BACKFILL_COMPLETED",
                "readiness": coverage,
                "operational_timezone": "Asia/Kolkata",
                "weather_backfill_window": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
                "weather_backfill": weather_runs,
                "daily_cycle": cycle_summary,
            },
            indent=2,
            default=str,
        )
    )
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
