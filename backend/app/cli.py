"""Developer and Operator CLI management commands for Agry-Key backend."""

import argparse
import json
import logging
import sys

from sqlalchemy import inspect, text

from app.core.config import settings
from app.core.database import Base, SessionLocal, engine

logger = logging.getLogger(__name__)


def check_demo_data() -> bool:
    """Verifies whether any rows with source_id == 'demo_seed' exist in any table."""
    db = SessionLocal()
    has_demo_data = False
    try:
        inspector = inspect(engine)
        for table_name in inspector.get_table_names():
            columns = [c["name"] for c in inspector.get_columns(table_name)]
            if "source_id" in columns:
                count = db.execute(
                    text(f"SELECT COUNT(*) FROM {table_name} WHERE source_id = 'demo_seed'")
                ).scalar() or 0
                if count > 0:
                    logger.critical(
                        f"CRITICAL: Table '{table_name}' contains {count} demo_seed rows."
                    )
                    has_demo_data = True
    finally:
        db.close()
    return has_demo_data


def seed_demo_data():
    """Manual developer CLI command to seed demo data. Strictly disallowed in production."""
    if getattr(settings, "is_deployed", False):
        print(f"ERROR: Cannot seed demo data in deployed environment '{settings.ENVIRONMENT}'.", file=sys.stderr)
        sys.exit(1)

    from scripts.seed_db import seed_database
    seed_database()
    print("Demo database seeding complete.")


def load_crop_data():
    """Load crop suitability and cost benchmarks from CSV templates."""
    from app.services.crop_data_loader import load_crop_suitability_and_costs
    db = SessionLocal()
    try:
        res = load_crop_suitability_and_costs(db)
        print(f"Loaded {res['suitability_loaded']} suitability records and {res['costs_loaded']} cost records from CSV templates.")
    finally:
        db.close()


def ingest_market_cmd(district: str | None = None, include_archive: bool = False):
    from app.intelligence.ingestion.market_ingestor import market_ingestor
    db = SessionLocal()
    try:
        if district:
            run = market_ingestor.ingest_district(db, district=district, allow_archive_fallback=include_archive)
            print(json.dumps({
                "job": run.job_name,
                "status": run.status,
                "fetched": run.records_fetched,
                "inserted": run.records_inserted,
                "skipped_duplicate": run.records_skipped_duplicate,
                "flagged": run.records_flagged,
                "rejected": run.records_rejected,
                "error": run.error_message,
            }, indent=2))
        else:
            from app.intelligence.ingestion.scheduler import ingestion_scheduler
            print(json.dumps(ingestion_scheduler.run_market_job(), indent=2))
    finally:
        db.close()


def ingest_weather_cmd(district: str = "Palakkad", days_back: int = 30):
    from app.intelligence.ingestion.weather_ingestor import weather_ingestor
    db = SessionLocal()
    try:
        run = weather_ingestor.ingest_district_history(db, district=district, days_back=days_back)
        print(json.dumps({
            "job": run.job_name,
            "status": run.status,
            "fetched": run.records_fetched,
            "inserted": run.records_inserted,
            "skipped_duplicate": run.records_skipped_duplicate,
            "flagged": run.records_flagged,
            "rejected": run.records_rejected,
            "error": run.error_message,
        }, indent=2))
    finally:
        db.close()


def ingest_costs_cmd(csv_path: str | None = None):
    from app.intelligence.ingestion.cost_ingestor import cost_ingestor
    db = SessionLocal()
    try:
        run = cost_ingestor.ingest_from_csv(db, csv_path=csv_path)
        print(json.dumps({
            "job": run.job_name,
            "status": run.status,
            "fetched": run.records_fetched,
            "inserted": run.records_inserted,
            "skipped_duplicate": run.records_skipped_duplicate,
            "error": run.error_message,
        }, indent=2))
    finally:
        db.close()


def run_ingestion_cycle_cmd():
    from app.intelligence.ingestion.scheduler import ingestion_scheduler
    print(json.dumps(ingestion_scheduler.run_full_cycle(), indent=2))


def backtest_prices_cmd(
    commodity: str,
    district: str = "Palakkad",
    market: str | None = None,
    frequency: str = "monthly",
    horizon: int = 6,
):
    from app.intelligence.forecasting.price_forecaster import price_forecaster_service
    db = SessionLocal()
    try:
        res = price_forecaster_service.evaluate_and_register_models(
            db=db,
            commodity=commodity,
            district=district,
            market=market,
            frequency=frequency,
            horizon=horizon,
        )
        print(json.dumps(res, indent=2))
    finally:
        db.close()


def main():
    parser = argparse.ArgumentParser(description="Agry-Key Backend CLI Management Tool")
    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    subparsers.add_parser("seed-demo", help="Seed developer demonstration data (non-production only)")
    subparsers.add_parser("verify-clean", help="Check database for demo_seed rows (fails if found)")
    subparsers.add_parser("load-crop-data", help="Load crop suitability and cost templates from CSV")

    mkt_parser = subparsers.add_parser("ingest-market", help="Run idempotent Agmarknet market ingestion")
    mkt_parser.add_argument("--district", default=None, help="Target district (default: priority districts)")
    mkt_parser.add_argument("--include-archive", action="store_true", help="Include archival reference fallback")

    wth_parser = subparsers.add_parser("ingest-weather", help="Run Open-Meteo historical weather ingestion")
    wth_parser.add_argument("--district", default="Palakkad", help="Target district")
    wth_parser.add_argument("--days-back", type=int, default=30, help="Historical days to fetch")

    cst_parser = subparsers.add_parser("ingest-costs", help="Ingest verified cultivation costs CSV")
    cst_parser.add_argument("--csv-path", default=None, help="Path to cultivation cost CSV")

    subparsers.add_parser("run-ingestion-cycle", help="Run full market + weather + cost + processing cycle")

    bt_parser = subparsers.add_parser("backtest-prices", help="Run chronological walk-forward forecasting evaluation")
    bt_parser.add_argument("--commodity", required=True, help="Commodity name")
    bt_parser.add_argument("--district", default="Palakkad", help="Target district")
    bt_parser.add_argument("--market", default=None, help="Specific market")
    bt_parser.add_argument("--frequency", default="monthly", choices=["daily", "weekly", "monthly"])
    bt_parser.add_argument("--horizon", type=int, default=6)

    args = parser.parse_args()

    if args.command == "seed-demo":
        seed_demo_data()
    elif args.command == "load-crop-data":
        load_crop_data()
    elif args.command == "ingest-market":
        ingest_market_cmd(district=args.district, include_archive=args.include_archive)
    elif args.command == "ingest-weather":
        ingest_weather_cmd(district=args.district, days_back=args.days_back)
    elif args.command == "ingest-costs":
        ingest_costs_cmd(csv_path=args.csv_path)
    elif args.command == "run-ingestion-cycle":
        run_ingestion_cycle_cmd()
    elif args.command == "backtest-prices":
        backtest_prices_cmd(
            commodity=args.commodity,
            district=args.district,
            market=args.market,
            frequency=args.frequency,
            horizon=args.horizon,
        )
    elif args.command == "verify-clean":
        if check_demo_data():
            print("FAILED: Database contains demo seed data.", file=sys.stderr)
            sys.exit(1)
        else:
            print("PASSED: Database is clean of demo seed data.")
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
