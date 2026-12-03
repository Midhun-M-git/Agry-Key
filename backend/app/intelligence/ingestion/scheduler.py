"""Automated background ingestion scheduler and pipeline runner."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import threading
from typing import Any, Dict, List, Optional

from app.core.config import settings
from app.core.database import SessionLocal
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.cost_ingestor import cost_ingestor
from app.intelligence.ingestion.market_ingestor import market_ingestor
from app.intelligence.ingestion.weather_ingestor import weather_ingestor
from app.models.economics import MarketPriceTrend
from app.models.ingestion import DataQualityReport, IngestionRun

logger = logging.getLogger(__name__)


class DataIngestionScheduler:
    """
    Coordinates independent ingestion jobs A-D with locking, retries, freshness transitions,
    and optional asyncio loop integration for single-worker server lifespans.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._task: Optional[asyncio.Task] = None
        self._stop_event: Optional[asyncio.Event] = None

    @staticmethod
    def _priority_districts() -> List[str]:
        raw = getattr(settings, "PRIORITY_DISTRICTS", "Palakkad")
        return [d.strip() for d in raw.split(",") if d.strip()]

    def run_market_job(self) -> List[Dict[str, Any]]:
        db = SessionLocal()
        results = []
        try:
            for district in self._priority_districts():
                run = market_ingestor.ingest_district(db, district=district, allow_archive_fallback=False)
                results.append({"district": district, "status": run.status, "inserted": run.records_inserted})
        finally:
            db.close()
        return results

    def run_weather_job(self, days_back: int = 7) -> List[Dict[str, Any]]:
        db = SessionLocal()
        results = []
        try:
            for district in self._priority_districts():
                run = weather_ingestor.ingest_district_history(db, district=district, days_back=days_back)
                results.append({"district": district, "status": run.status, "inserted": run.records_inserted})
        finally:
            db.close()
        return results

    def run_cost_job(self, csv_path: Optional[str] = None) -> Dict[str, Any]:
        db = SessionLocal()
        try:
            run = cost_ingestor.ingest_from_csv(db, csv_path=csv_path)
            return {"status": run.status, "inserted": run.records_inserted}
        finally:
            db.close()

    def run_data_processing_job(self) -> Dict[str, Any]:
        """Job D: Marks aged LIVE market rows as STALE and generates summary DataQualityReport."""
        db = SessionLocal()
        started = datetime.now(timezone.utc)
        stale_hours = int(getattr(settings, "MARKET_STALE_HOURS", 48))
        cutoff = started - timedelta(hours=stale_hours)
        updated_stale = 0
        try:
            live_rows = (
                db.query(MarketPriceTrend)
                .filter(MarketPriceTrend.data_quality == DataQuality.LIVE.value)
                .all()
            )
            for row in live_rows:
                f_at = row.fetched_at
                if f_at is not None:
                    f_utc = f_at if f_at.tzinfo is not None else f_at.replace(tzinfo=timezone.utc)
                    if f_utc < cutoff:
                        row.data_quality = DataQuality.STALE.value
                        row.is_live = False
                        updated_stale += 1

            run = IngestionRun(
                job_name="data_processing",
                status="SUCCESS",
                started_at=started,
                completed_at=datetime.now(timezone.utc),
                records_fetched=len(live_rows),
                records_inserted=updated_stale,
            )
            db.add(run)
            db.commit()
            return {"status": "SUCCESS", "transitioned_to_stale": updated_stale}
        except Exception as exc:
            db.rollback()
            logger.exception(f"[DataIngestionScheduler] Processing job failed: {exc}")
            return {"status": "FAILED", "error": str(exc)}
        finally:
            db.close()

    def run_full_cycle(self) -> Dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            return {"status": "SKIPPED", "reason": "Ingestion cycle already running"}
        try:
            market_res = self.run_market_job()
            weather_res = self.run_weather_job()
            cost_res = self.run_cost_job()
            proc_res = self.run_data_processing_job()
            return {
                "status": "COMPLETED",
                "market": market_res,
                "weather": weather_res,
                "cost": cost_res,
                "processing": proc_res,
            }
        finally:
            self._lock.release()

    async def _periodic_loop(self, interval_seconds: int) -> None:
        assert self._stop_event is not None
        while not self._stop_event.is_set():
            try:
                await asyncio.to_thread(self.run_full_cycle)
            except Exception as exc:
                logger.error(f"[DataIngestionScheduler] Loop iteration error: {exc}")
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=interval_seconds)
            except asyncio.TimeoutError:
                continue

    def start(self) -> None:
        if not getattr(settings, "ENABLE_BACKGROUND_SCHEDULER", False):
            return
        if str(settings.ENVIRONMENT).lower() in ("test", "testing"):
            return
        if self._task is not None and not self._task.done():
            return
        interval_mins = max(15, int(getattr(settings, "WEATHER_INGESTION_INTERVAL_MINUTES", 180)))
        self._stop_event = asyncio.Event()
        self._task = asyncio.create_task(self._periodic_loop(interval_mins * 60))
        logger.info(f"[DataIngestionScheduler] Started periodic background ingestion (interval={interval_mins}m)")

    async def stop(self) -> None:
        if self._stop_event is not None:
            self._stop_event.set()
        if self._task is not None:
            try:
                await asyncio.wait_for(self._task, timeout=5.0)
            except Exception:
                self._task.cancel()
            self._task = None


ingestion_scheduler = DataIngestionScheduler()

