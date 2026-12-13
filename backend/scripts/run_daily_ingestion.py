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


def main() -> int:
    parser = argparse.ArgumentParser(description="Agry-Key M6.7 Agricultural Knowledge Base Ingestion Worker")
    parser.add_argument("--mode", choices=["daily", "backfill"], default="daily")
    parser.add_argument("--districts", type=str, default=None, help="Comma-separated priority districts")
    parser.add_argument("--days-back", type=int, default=30, help="Lookback days for weather backfill mode")
    parser.add_argument("--fuel-csv", type=str, default=None)
    parser.add_argument("--production-csv", type=str, default=None)
    parser.add_argument("--cost-csv", type=str, default=None)
    parser.add_argument("--dry-run", action="store_true", help="Print plan without writing to database")
    args = parser.parse_args()

    if args.districts:
        os.environ["PRIORITY_DISTRICTS"] = args.districts
        settings.PRIORITY_DISTRICTS = args.districts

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

    if args.mode == "daily":
        summary = ingestion_scheduler.run_full_cycle(
            fuel_csv_path=args.fuel_csv,
            production_csv_path=args.production_csv,
            cost_csv_path=args.cost_csv,
        )
        print(json.dumps(summary, indent=2, default=str))
        return 0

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
            weather_runs.append({"district": district, "status": status, "inserted": total_inserted, "runs": len(runs)})
    finally:
        db.close()

    cycle_summary = ingestion_scheduler.run_full_cycle(
        fuel_csv_path=args.fuel_csv,
        production_csv_path=args.production_csv,
        cost_csv_path=args.cost_csv,
    )
    print(
        json.dumps(
            {
                "status": "BACKFILL_COMPLETED",
                "operational_timezone": "Asia/Kolkata",
                "weather_backfill_window": {"start": start_dt.isoformat(), "end": end_dt.isoformat()},
                "weather_backfill": weather_runs,
                "daily_cycle": cycle_summary,
            },
            indent=2,
            default=str,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
