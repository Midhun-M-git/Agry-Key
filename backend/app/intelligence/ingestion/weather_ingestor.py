"""Open-Meteo Historical Archive & Short-Range Weather Ingestion Engine."""

from datetime import date, datetime, timedelta, timezone
import json
import logging
import time
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

try:
    import httpx
except ImportError:
    httpx = None

from app.core.config import settings
from app.intelligence.constants import DISTRICT_CENTROIDS, DataQuality, ValidationStatus
from app.intelligence.processing.normalizer import (
    build_weather_dedupe_key,
    normalize_district_name,
    normalize_state_name,
)
from app.intelligence.processing.validator import validate_weather_record
from app.models.climate import WeatherObservation
from app.models.ingestion import DataQualityReport, IngestionRun

logger = logging.getLogger(__name__)


class WeatherIngestor:
    """Ingests Open-Meteo historical daily archive weather and operational forecast observations."""

    DAILY_ARCHIVE_VARS = (
        "precipitation_sum,temperature_2m_max,temperature_2m_min,temperature_2m_mean,"
        "relative_humidity_2m_mean,wind_speed_10m_max,shortwave_radiation_sum,"
        "et0_fao_evapotranspiration"
    )
    HOURLY_SOIL_VAR = "soil_moisture_0_to_7cm"

    def __init__(self, timeout_seconds: int = 15, max_retries: int = 3):
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(1, max_retries)
        self.archive_url = getattr(settings, "OPEN_METEO_ARCHIVE_URL", "https://archive-api.open-meteo.com/v1/archive")
        self.forecast_url = getattr(settings, "OPEN_METEO_FORECAST_URL", "https://api.open-meteo.com/v1/forecast")

    def _http_get_with_retry(self, url: str, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        if httpx is None:
            return None
        headers = {
            "User-Agent": "AgryKey-Agriculture/1.0 (https://agrykey.in)",
            "Accept": "application/json",
        }
        last_exc: Optional[Exception] = None
        for attempt in range(self.max_retries):
            try:
                with httpx.Client(timeout=self.timeout_seconds, headers=headers) as client:
                    resp = client.get(url, params=params)
                if resp.status_code == 429:
                    retry_after = float(resp.headers.get("Retry-After", 2 ** attempt))
                    if attempt < self.max_retries - 1:
                        time.sleep(min(retry_after, 5.0))
                        continue
                    resp.raise_for_status()
                resp.raise_for_status()
                return resp.json()
            except Exception as exc:
                last_exc = exc
                logger.warning(f"[WeatherIngestor] HTTP attempt {attempt + 1}/{self.max_retries} failed: {exc}")
                if attempt < self.max_retries - 1:
                    time.sleep(min(2 ** attempt, 4.0))
        if last_exc:
            raise last_exc
        return None

    def fetch_historical_weather(
        self,
        latitude: float,
        longitude: float,
        district: str,
        state: str,
        start_date: date,
        end_date: date,
        spatial_precision: str = "DISTRICT_CENTROID",
    ) -> List[Dict[str, Any]]:
        """Fetches daily historical meteorological observations from Open-Meteo Archive API."""
        params = {
            "latitude": latitude,
            "longitude": longitude,
            "start_date": start_date.isoformat(),
            "end_date": end_date.isoformat(),
            "daily": self.DAILY_ARCHIVE_VARS,
            "hourly": self.HOURLY_SOIL_VAR,
            "timezone": "auto",
        }
        payload = self._http_get_with_retry(self.archive_url, params)
        if not payload or "daily" not in payload:
            return []

        daily = payload.get("daily", {})
        dates = daily.get("time", []) or []
        if not dates:
            return []

        # Aggregate hourly soil_moisture_0_to_7cm to daily mean if returned
        hourly = payload.get("hourly", {}) or {}
        hourly_times = hourly.get("time", []) or []
        hourly_soil = hourly.get(self.HOURLY_SOIL_VAR, []) or []
        daily_soil_map: Dict[str, List[float]] = {}
        for idx, ts in enumerate(hourly_times):
            if idx < len(hourly_soil) and hourly_soil[idx] is not None:
                day_key = str(ts)[:10]
                daily_soil_map.setdefault(day_key, []).append(float(hourly_soil[idx]))

        now = datetime.now(timezone.utc)
        records: List[Dict[str, Any]] = []
        for i, day_str in enumerate(dates):
            def _pick(key: str) -> Optional[float]:
                arr = daily.get(key, []) or []
                return float(arr[i]) if i < len(arr) and arr[i] is not None else None

            soil_vals = daily_soil_map.get(str(day_str), [])
            soil_mean = round(sum(soil_vals) / len(soil_vals), 4) if soil_vals else None

            records.append({
                "state": normalize_state_name(state),
                "district": normalize_district_name(district),
                "latitude": latitude,
                "longitude": longitude,
                "spatial_precision": spatial_precision,
                "observation_date": day_str,
                "observation_type": "HISTORICAL_DAILY",
                "rainfall_mm": _pick("precipitation_sum"),
                "temp_max_c": _pick("temperature_2m_max"),
                "temp_min_c": _pick("temperature_2m_min"),
                "temp_mean_c": _pick("temperature_2m_mean"),
                "relative_humidity_pct": _pick("relative_humidity_2m_mean"),
                "wind_speed_max_kmh": _pick("wind_speed_10m_max"),
                "solar_radiation_mj_m2": _pick("shortwave_radiation_sum"),
                "et0_evapotranspiration_mm": _pick("et0_fao_evapotranspiration"),
                "soil_moisture_0_to_7cm": soil_mean,
                "source_name": "Open-Meteo Historical Archive",
                "data_quality": DataQuality.HISTORICAL.value,
                "fetched_at": now,
            })
        return records

    def ingest_observations(
        self,
        db: Session,
        records: List[Dict[str, Any]],
        job_name: str = "weather_ingestion",
    ) -> IngestionRun:
        run = IngestionRun(
            job_name=job_name,
            status="RUNNING",
            started_at=datetime.now(timezone.utc),
            records_fetched=len(records),
        )
        db.add(run)
        db.flush()

        inserted = 0
        skipped_dup = 0
        flagged = 0
        rejected = 0
        seen_keys = set()

        try:
            pending = []
            for raw in records:
                res = validate_weather_record(raw)
                if res.status == ValidationStatus.REJECTED or res.normalized is None:
                    rejected += 1
                    continue
                norm = res.normalized
                dedupe_key = build_weather_dedupe_key(
                    district=norm["district"],
                    observation_date=norm["observation_date"],
                    observation_type=norm["observation_type"],
                    latitude=norm["latitude"],
                    longitude=norm["longitude"],
                    spatial_precision=norm["spatial_precision"],
                )
                if dedupe_key in seen_keys:
                    skipped_dup += 1
                    continue

                seen_keys.add(dedupe_key)
                pending.append((dedupe_key, norm, res.status))

            # Batch duplicate checks for multi-year archives instead of one round trip per day.
            existing = set()
            for i in range(0, len(pending), 500):
                keys = [key for key, _, _ in pending[i:i + 500]]
                existing.update(key for key, in db.query(WeatherObservation.dedupe_key)
                                .filter(WeatherObservation.dedupe_key.in_(keys)))
            for dedupe_key, norm, status in pending:
                if dedupe_key in existing:
                    skipped_dup += 1
                    continue
                if status == ValidationStatus.FLAGGED:
                    flagged += 1

                db.add(
                    WeatherObservation(
                        state=norm["state"],
                        district=norm["district"],
                        latitude=norm["latitude"],
                        longitude=norm["longitude"],
                        spatial_precision=norm["spatial_precision"],
                        observation_date=norm["observation_date"],
                        observation_type=norm["observation_type"],
                        rainfall_mm=norm["rainfall_mm"],
                        temp_max_c=norm["temp_max_c"],
                        temp_min_c=norm["temp_min_c"],
                        temp_mean_c=norm["temp_mean_c"],
                        relative_humidity_pct=norm["relative_humidity_pct"],
                        wind_speed_max_kmh=norm["wind_speed_max_kmh"],
                        solar_radiation_mj_m2=norm["solar_radiation_mj_m2"],
                        et0_evapotranspiration_mm=norm["et0_evapotranspiration_mm"],
                        soil_moisture_0_to_7cm=norm["soil_moisture_0_to_7cm"],
                        source_name=norm["source_name"],
                        data_quality=norm["data_quality"],
                        validation_status=norm["validation_status"],
                        validation_notes=norm["validation_notes"],
                        dedupe_key=dedupe_key,
                        fetched_at=norm["fetched_at"],
                    )
                )
                inserted += 1

            now = datetime.now(timezone.utc)
            run.status = "SUCCESS" if (inserted > 0 or skipped_dup > 0) else ("PARTIAL" if rejected > 0 else "SKIPPED")
            run.records_inserted = inserted
            run.records_skipped_duplicate = skipped_dup
            run.records_flagged = flagged
            run.records_rejected = rejected
            run.completed_at = now

            total = db.query(WeatherObservation).count()
            valid_c = db.query(WeatherObservation).filter(WeatherObservation.validation_status == ValidationStatus.VALID.value).count()
            flagged_c = db.query(WeatherObservation).filter(WeatherObservation.validation_status == ValidationStatus.FLAGGED.value).count()
            latest_obs = db.query(WeatherObservation.observation_date).order_by(WeatherObservation.observation_date.desc()).first()

            db.add(
                DataQualityReport(
                    dataset_type="weather",
                    region_key="ALL",
                    data_quality=DataQuality.HISTORICAL.value if total > 0 else DataQuality.UNAVAILABLE.value,
                    total_records=total,
                    valid_records=valid_c,
                    flagged_records=flagged_c,
                    rejected_records=rejected,
                    last_observation_date=latest_obs[0] if latest_obs else None,
                    last_successful_fetch=now if total > 0 else None,
                    created_at=now,
                )
            )
            db.commit()
            db.refresh(run)
            return run
        except Exception as exc:
            db.rollback()
            logger.exception(f"[WeatherIngestor] Failed: {exc}")
            failed_run = IngestionRun(
                job_name=job_name,
                status="FAILED",
                started_at=run.started_at,
                completed_at=datetime.now(timezone.utc),
                records_fetched=len(records),
                error_message=str(exc),
            )
            db.add(failed_run)
            db.commit()
            db.refresh(failed_run)
            return failed_run

    def ingest_district_history(
        self,
        db: Session,
        district: str = "Palakkad",
        days_back: int = 30,
    ) -> IngestionRun:
        clean_dist = normalize_district_name(district)
        if clean_dist not in DISTRICT_CENTROIDS:
            run = IngestionRun(
                job_name="weather_ingestion",
                status="SKIPPED",
                started_at=datetime.now(timezone.utc),
                completed_at=datetime.now(timezone.utc),
                error_message=f"No configured coordinates for district '{district}'",
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return run

        state, lat, lng = DISTRICT_CENTROIDS[clean_dist]
        # Open-Meteo archive lags ~2 days behind current UTC date
        end_d = datetime.now(timezone.utc).date() - timedelta(days=2)
        start_d = end_d - timedelta(days=max(1, days_back))
        try:
            records = self.fetch_historical_weather(
                latitude=lat,
                longitude=lng,
                district=clean_dist,
                state=state,
                start_date=start_d,
                end_date=end_d,
                spatial_precision="DISTRICT_CENTROID",
            )
            return self.ingest_observations(db, records, job_name="weather_ingestion")
        except Exception as exc:
            run = IngestionRun(
                job_name="weather_ingestion",
                status="FAILED",
                started_at=datetime.now(timezone.utc),
                completed_at=datetime.now(timezone.utc),
                error_message=str(exc),
                details_json=json.dumps({"district": clean_dist}),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return run

    def backfill_district_history(
        self,
        db: Session,
        district: str = "Palakkad",
        start_date: Optional[date] = None,
        end_date: Optional[date] = None,
        chunk_days: int = 180,
    ) -> List[IngestionRun]:
        """Chunked, idempotent multi-year Open-Meteo archive backfill for a configured district."""
        clean_dist = normalize_district_name(district)
        if clean_dist not in DISTRICT_CENTROIDS:
            return []
        state, lat, lng = DISTRICT_CENTROIDS[clean_dist]
        max_end = datetime.now(timezone.utc).date() - timedelta(days=2)
        eff_end = min(end_date, max_end) if end_date else max_end
        eff_start = start_date or (eff_end - timedelta(days=365 * 3))
        if eff_start > eff_end:
            return []

        runs: List[IngestionRun] = []
        cursor = eff_start
        while cursor <= eff_end:
            chunk_end = min(eff_end, cursor + timedelta(days=max(1, chunk_days) - 1))
            records = self.fetch_historical_weather(
                latitude=lat,
                longitude=lng,
                district=clean_dist,
                state=state,
                start_date=cursor,
                end_date=chunk_end,
                spatial_precision="DISTRICT_CENTROID",
            )
            run = self.ingest_observations(db, records, job_name="weather_backfill")
            runs.append(run)
            cursor = chunk_end + timedelta(days=1)
        return runs

    def ingest_forecast_for_district(
        self,
        db: Session,
        district: str = "Palakkad",
        forecast_days: int = 7,
    ) -> IngestionRun:
        """Ingests short-range forecast weather strictly tagged FORECAST_DAILY / ESTIMATED."""
        clean_dist = normalize_district_name(district)
        if clean_dist not in DISTRICT_CENTROIDS:
            run = IngestionRun(
                job_name="weather_forecast_ingestion",
                status="SKIPPED",
                started_at=datetime.now(timezone.utc),
                completed_at=datetime.now(timezone.utc),
                error_message=f"No configured coordinates for district '{district}'",
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return run

        state, lat, lng = DISTRICT_CENTROIDS[clean_dist]
        params = {
            "latitude": lat,
            "longitude": lng,
            "daily": "precipitation_sum,temperature_2m_max,temperature_2m_min,temperature_2m_mean,relative_humidity_2m_mean,et0_fao_evapotranspiration",
            "forecast_days": max(1, min(16, int(forecast_days))),
            "timezone": "auto",
        }
        try:
            payload = self._http_get_with_retry(self.forecast_url, params)
            daily = (payload or {}).get("daily", {})
            dates = daily.get("time", []) or []
            now = datetime.now(timezone.utc)
            records: List[Dict[str, Any]] = []
            for i, day_str in enumerate(dates):
                def _pick(key: str) -> Optional[float]:
                    arr = daily.get(key, []) or []
                    return float(arr[i]) if i < len(arr) and arr[i] is not None else None

                records.append({
                    "state": state,
                    "district": clean_dist,
                    "latitude": lat,
                    "longitude": lng,
                    "spatial_precision": "DISTRICT_CENTROID",
                    "observation_date": day_str,
                    "observation_type": "FORECAST_DAILY",
                    "rainfall_mm": _pick("precipitation_sum"),
                    "temp_max_c": _pick("temperature_2m_max"),
                    "temp_min_c": _pick("temperature_2m_min"),
                    "temp_mean_c": _pick("temperature_2m_mean"),
                    "relative_humidity_pct": _pick("relative_humidity_2m_mean"),
                    "et0_evapotranspiration_mm": _pick("et0_fao_evapotranspiration"),
                    "source_name": "Open-Meteo Forecast",
                    "data_quality": DataQuality.ESTIMATED.value,
                    "fetched_at": now,
                })
            return self.ingest_observations(db, records, job_name="weather_forecast_ingestion")
        except Exception as exc:
            run = IngestionRun(
                job_name="weather_forecast_ingestion",
                status="FAILED",
                started_at=datetime.now(timezone.utc),
                completed_at=datetime.now(timezone.utc),
                error_message=str(exc),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return run


weather_ingestor = WeatherIngestor()

