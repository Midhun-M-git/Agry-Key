"""Automated background ingestion scheduler and pipeline runner."""

import asyncio
from datetime import datetime, timedelta, timezone
import logging
import os
import threading
from typing import Any, Callable, Dict, List, Optional
from zoneinfo import ZoneInfo

from app.core.config import settings
from app.core.database import SessionLocal
from app.intelligence.constants import DISTRICT_CENTROIDS, DataQuality, ValidationStatus
from app.intelligence.ingestion.cost_ingestor import cost_ingestor
from app.intelligence.ingestion.fuel_ingestor import fuel_ingestor
from app.intelligence.ingestion.market_ingestor import market_ingestor
from app.intelligence.ingestion.production_ingestor import production_ingestor
from app.intelligence.ingestion.soil_ingestor import soil_ingestor
from app.intelligence.ingestion.weather_ingestor import weather_ingestor

IST_TZ = ZoneInfo("Asia/Kolkata")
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
                run = market_ingestor.ingest_paginated_from_data_gov(db, district=district, resume=True)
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

    def run_history_job(self) -> Dict[str, Any]:
        path = getattr(settings, "MARKET_HISTORY_CSV_PATH", None)
        if not path:
            return {"status": "SKIPPED", "reason": "No historical market export configured"}
        if not os.path.exists(path):
            return {"status": "FAILED", "error": "FileNotFoundError"}
        try:
            with SessionLocal() as db:
                run = market_ingestor.ingest_historical_csv(db, path)
                return {"status": run.status, "inserted": run.records_inserted, "rejected": run.records_rejected}
        except Exception as exc:
            logger.exception("[DataIngestionScheduler] Historical market CSV import failed")
            return {"status": "FAILED", "error": type(exc).__name__}

    def run_training_cycle(self) -> Dict[str, Any]:
        """Run in an external worker, including when the web instance sleeps."""
        from app.intelligence.forecasting.learning import training_report

        if not self._lock.acquire(blocking=False):
            return {"status": "SKIPPED"}
        try:
            districts = self._priority_districts()
            history = self.run_history_job()
            markets = []
            for district in districts:
                try:
                    with SessionLocal() as db:
                        run = market_ingestor.ingest_paginated_from_data_gov(
                            db, district=district, resume=True)
                        markets.append({"district": district, "status": run.status,
                                        "inserted": run.records_inserted})
                except Exception as exc:
                    markets.append({"district": district, "status": "FAILED", "error": type(exc).__name__})
            # Continue evaluating existing observations after an upstream outage.
            try:
                learning = self.run_learning_job()
            except Exception as exc:
                logger.exception("[DataIngestionScheduler] Learning step failed")
                learning = {"failed": 1, "error": type(exc).__name__}
            try:
                maturity = self._matured()
            except Exception as exc:
                logger.exception("[DataIngestionScheduler] Matured forecast evaluation failed")
                maturity = {"status": "FAILED", "error": type(exc).__name__}
            with SessionLocal() as db:
                report = training_report(db, districts)
            complete = (history["status"] in {"SKIPPED", "SUCCESS"} and bool(markets)
                        and all(m["status"] == "SUCCESS" for m in markets)
                        and maturity.get("status") != "FAILED")
            return {"status": "COMPLETED" if complete and not learning.get("failed", 0) else "PARTIAL",
                    "market": markets, "historical_market": history, "learning": learning, "evaluation": maturity,
                    "readiness": report}
        finally:
            self._lock.release()

    def run_learning_job(self) -> Dict[str, Any]:
        from app.intelligence.forecasting.learning import refresh_price_candidates

        with SessionLocal() as db:
            from app.services.adaptive_agro_engine import learn_live_prices
            count = learn_live_prices(db, self._priority_districts())
            return {"live_price_updates": count, **refresh_price_candidates(db, self._priority_districts())}

    @staticmethod
    def _matured() -> Dict[str, Any]:
        from app.services.forecast_evaluation import evaluate_matured

        with SessionLocal() as db:
            return evaluate_matured(db)

    def run_cost_job(self, csv_path: Optional[str] = None) -> Dict[str, Any]:
        db = SessionLocal()
        try:
            run = cost_ingestor.ingest_from_csv(db, csv_path=csv_path or settings.CULTIVATION_COST_CSV_PATH)
            return {"status": run.status, "inserted": run.records_inserted}
        finally:
            db.close()

    def run_fuel_job(self, csv_path: Optional[str] = None) -> Dict[str, Any]:
        resolved_path = csv_path or os.getenv("FUEL_PPAC_CSV_PATH")
        db = SessionLocal()
        try:
            if resolved_path and os.path.exists(resolved_path):
                run = fuel_ingestor.ingest_from_csv(db, csv_path=resolved_path)
                return {"status": run.status, "inserted": run.records_inserted, "source": "csv"}
            # Live PPAC metro-city daily PDF fallback
            from app.intelligence.ingestion.ppac_fuel_source import fetch_ppac_fuel_records
            records = fetch_ppac_fuel_records()
            if not records:
                return {"status": "SKIPPED", "reason": "No PPAC fuel CSV path configured and live PPAC fetch returned no records"}
            run = fuel_ingestor.ingest_records(db, records, job_name="ppac_fuel_pdf_ingestion")
            return {"status": run.status, "inserted": run.records_inserted, "source": "ppac_pdf"}
        except Exception as exc:
            logger.warning(f"[DataIngestionScheduler] PPAC live fuel fetch failed: {exc}")
            return {"status": "FAILED", "error": str(exc)}
        finally:
            db.close()

    def run_production_job(self, csv_path: Optional[str] = None) -> Dict[str, Any]:
        resolved_path = csv_path or settings.CROP_PRODUCTION_CSV_PATH
        if not resolved_path or not os.path.exists(resolved_path):
            return {"status": "SKIPPED", "reason": "No DES/UPAg production CSV path configured"}
        db = SessionLocal()
        try:
            run = production_ingestor.ingest_from_csv(db, csv_path=resolved_path)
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

    def run_forecast_weather_job(self, forecast_days: int = 7) -> List[Dict[str, Any]]:
        db = SessionLocal()
        results = []
        try:
            for district in self._priority_districts():
                run = weather_ingestor.ingest_forecast_for_district(db, district=district, forecast_days=forecast_days)
                results.append({"district": district, "status": run.status, "inserted": run.records_inserted})
        finally:
            db.close()
        return results

    def run_soil_spatial_job(self) -> List[Dict[str, Any]]:
        db = SessionLocal()
        results = []
        try:
            for district in self._priority_districts():
                key = district.strip().title()
                if key not in DISTRICT_CENTROIDS:
                    continue
                state, lat, lng = DISTRICT_CENTROIDS[key]
                try:
                    row = soil_ingestor.get_or_fetch_soilgrids(
                        db, latitude=lat, longitude=lng, state=state, district=key, allow_remote=True
                    )
                    if row is not None:
                        db.commit()
                    results.append({"district": key, "cached": row is not None})
                except Exception:
                    db.rollback()
                    logger.exception("[DataIngestionScheduler] SoilGrids cache commit failed for %s", key)
                    results.append({"district": key, "cached": False, "status": "FAILED"})
        finally:
            db.close()
        return results

    def check_freshness_and_drift(self) -> Dict[str, Any]:
        """Logs stale datasets and reconciles matured forecasts for drift detection."""
        from app.services.financial_decision_service import reconcile_and_evaluate_forecasts

        db = SessionLocal()
        try:
            stale_count = (
                db.query(MarketPriceTrend)
                .filter(MarketPriceTrend.data_quality == DataQuality.STALE.value)
                .count()
            )
            recon = reconcile_and_evaluate_forecasts(db, persist_actuals=True)
            drift_alert = False
            metrics = recon.get("metrics") or {}
            if recon.get("sufficient_evidence") and metrics.get("mape") is not None and metrics["mape"] > 25.0:
                drift_alert = True
                logger.warning(f"[DataIngestionScheduler] Forecast drift alert: MAPE={metrics['mape']:.2f}%")
            return {
                "stale_market_records": stale_count,
                "reconciliation_status": recon.get("status"),
                "drift_alert": drift_alert,
            }
        finally:
            db.close()

    @staticmethod
    def _run_isolated_step(name: str, fn: Callable[[], Any]) -> Any:
        try:
            return fn()
        except Exception as exc:
            logger.exception(f"[DataIngestionScheduler] Step '{name}' failed: {exc}")
            return {"status": "FAILED", "error": str(exc)}

    @classmethod
    def _result_contains_failure(cls, result: Any) -> bool:
        """Detect failed/partial results, including per-district entries and learning counters."""
        if isinstance(result, dict):
            if str(result.get("status") or "").upper() in {"FAILED", "PARTIAL"}:
                return True
            failed_count = result.get("failed")
            if isinstance(failed_count, (int, float)) and failed_count > 0:
                return True
            return any(cls._result_contains_failure(value) for value in result.values())
        if isinstance(result, (list, tuple)):
            return any(cls._result_contains_failure(item) for item in result)
        return False

    def run_full_cycle(
        self,
        *,
        fuel_csv_path: Optional[str] = None,
        production_csv_path: Optional[str] = None,
        cost_csv_path: Optional[str] = None,
    ) -> Dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            return {"status": "SKIPPED", "reason": "Ingestion cycle already running"}
        try:
            now_ist = datetime.now(IST_TZ)
            step_results = {
                "historical_market": self._run_isolated_step("historical_market", self.run_history_job),
                "market": self._run_isolated_step("market", self.run_market_job),
                "weather": self._run_isolated_step("weather", self.run_weather_job),
                "forecast_weather": self._run_isolated_step("forecast_weather", self.run_forecast_weather_job),
                "soil_spatial": self._run_isolated_step("soil_spatial", self.run_soil_spatial_job),
                "fuel": self._run_isolated_step("fuel", lambda: self.run_fuel_job(csv_path=fuel_csv_path)),
                "production": self._run_isolated_step(
                    "production", lambda: self.run_production_job(csv_path=production_csv_path)
                ),
                "cost": self._run_isolated_step("cost", lambda: self.run_cost_job(csv_path=cost_csv_path)),
                "processing": self._run_isolated_step("processing", self.run_data_processing_job),
                "learning": self._run_isolated_step("learning", self.run_learning_job),
                "matured_forecasts": self._run_isolated_step("matured_forecasts", self._matured),
                "freshness_and_drift": self._run_isolated_step(
                    "freshness_and_drift", self.check_freshness_and_drift
                ),
            }
            failed_steps = [
                name for name, result in step_results.items() if self._result_contains_failure(result)
            ]
            return {
                "status": "PARTIAL" if failed_steps else "COMPLETED",
                "failed_steps": failed_steps,
                "operational_timezone": "Asia/Kolkata",
                "operational_date_ist": now_ist.date().isoformat(),
                **step_results,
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

