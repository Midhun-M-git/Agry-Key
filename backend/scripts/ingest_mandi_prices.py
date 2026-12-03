"""Scheduled ingestion job to append validated Agmarknet prices into market_price_trends."""

import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.core.database import Base, SessionLocal, engine
from app.intelligence.ingestion.market_ingestor import market_ingestor
from app.services.agmarknet_fetcher import agmarknet_fetcher


def ingest_agmarknet_prices(
    district: str | None = None,
    state: str | None = None,
    allow_archive_fallback: bool = True,
):
    """Runs idempotent, append-only ingestion without overwriting historical observations."""
    print("Ingesting Agmarknet Mandi Prices via validated append-only pipeline...")
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()

    try:
        records = agmarknet_fetcher.fetch_live_mandi_prices(
            district=district,
            state=state,
            allow_archive_fallback=allow_archive_fallback,
        )
        run = market_ingestor.ingest_records(db, records, job_name="cli_market_ingestion")
        print(
            f"Ingestion finished [{run.status}]: fetched={run.records_fetched}, "
            f"inserted={run.records_inserted}, duplicates_skipped={run.records_skipped_duplicate}, "
            f"flagged={run.records_flagged}, rejected={run.records_rejected}"
        )
        return run
    finally:
        db.close()


if __name__ == "__main__":
    ingest_agmarknet_prices()
