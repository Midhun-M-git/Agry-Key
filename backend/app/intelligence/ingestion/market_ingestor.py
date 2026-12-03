"""Append-oriented, idempotent Market Price Ingestion Engine."""

from datetime import datetime, timezone
import hashlib
import json
import logging
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.core.config import settings
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.processing.normalizer import (
    build_market_dedupe_key,
    normalize_commodity_name,
    normalize_district_name,
    parse_fetched_at,
)
from app.intelligence.processing.validator import validate_market_record
from app.models.economics import MarketPriceRawRecord, MarketPriceTrend
from app.models.ingestion import DataQualityReport, IngestionRun
from app.services.agmarknet_fetcher import AgmarknetFetcher, agmarknet_fetcher

logger = logging.getLogger(__name__)


class MarketIngestor:
    """Collects, archives raw payloads, validates, normalizes, and appends historical mandi observations."""

    def __init__(self, fetcher: Optional[AgmarknetFetcher] = None):
        self.fetcher = fetcher or agmarknet_fetcher

    @staticmethod
    def _hash_raw_record(record: Dict[str, Any]) -> str:
        serialized = json.dumps(record, sort_keys=True, default=str)
        return hashlib.sha256(serialized.encode("utf-8")).hexdigest()

    def _archive_raw_record(
        self,
        db: Session,
        raw: Dict[str, Any],
        source_name: str,
        status: str,
        error_detail: Optional[str] = None,
    ) -> None:
        raw_payload_obj = raw.get("raw_record", raw)
        record_hash = self._hash_raw_record({
            "source": source_name,
            "payload": raw_payload_obj,
        })
        existing_raw = (
            db.query(MarketPriceRawRecord)
            .filter(MarketPriceRawRecord.record_hash == record_hash)
            .first()
        )
        if existing_raw:
            return
        fetched_at, _ = parse_fetched_at(raw.get("fetched_at"))
        db.add(
            MarketPriceRawRecord(
                source_name=source_name,
                record_hash=record_hash,
                raw_payload=json.dumps(raw_payload_obj, default=str, ensure_ascii=False),
                processing_status=status,
                error_detail=error_detail,
                fetched_at=fetched_at,
            )
        )

    def _get_historical_prices_for_outlier_check(
        self,
        db: Session,
        commodity: str,
        district: str,
        price_unit: str,
    ) -> List[float]:
        rows = (
            db.query(MarketPriceTrend.modal_price)
            .filter(
                MarketPriceTrend.commodity_name == commodity,
                MarketPriceTrend.district == district,
                MarketPriceTrend.price_unit == price_unit,
                MarketPriceTrend.validation_status != ValidationStatus.REJECTED.value,
            )
            .order_by(MarketPriceTrend.observation_date.desc())
            .limit(90)
            .all()
        )
        return [float(r[0]) for r in rows if r[0] is not None]

    def ingest_records(
        self,
        db: Session,
        records: List[Dict[str, Any]],
        job_name: str = "market_ingestion",
    ) -> IngestionRun:
        """
        Validates, normalizes, archives raw payloads, and appends non-duplicate
        historical observations into market_price_trends. Never overwrites existing dates.
        """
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
        seen_batch_keys = set()
        rejection_reasons: List[str] = []

        try:
            stale_hours = int(getattr(settings, "MARKET_STALE_HOURS", 48))

            for raw in records:
                source_name = str(raw.get("official_source") or raw.get("source") or "unknown_market_source")
                norm_comm = normalize_commodity_name(raw.get("commodity_name") or raw.get("commodity") or raw.get("crop"))
                norm_dist = normalize_district_name(raw.get("district"))
                raw_unit = (raw.get("price_unit") or raw.get("unit") or "quintal").strip().lower()

                hist_prices: List[float] = []
                if norm_comm and norm_dist:
                    hist_prices = self._get_historical_prices_for_outlier_check(
                        db, norm_comm, norm_dist, raw_unit
                    )

                validation = validate_market_record(
                    raw,
                    historical_modal_prices=hist_prices,
                    stale_hours=stale_hours,
                )

                if validation.status == ValidationStatus.REJECTED or validation.normalized is None:
                    rejected += 1
                    err_txt = "; ".join(validation.reasons)
                    rejection_reasons.append(err_txt)
                    self._archive_raw_record(db, raw, source_name, "REJECTED", err_txt)
                    continue

                norm = validation.normalized
                dedupe_key = build_market_dedupe_key(
                    source=norm["official_source"],
                    commodity=norm["commodity_name"],
                    market=norm["mandi_name"],
                    variety=norm.get("variety"),
                    grade=norm.get("grade"),
                    observation_date=norm["observation_date"],
                )

                if dedupe_key in seen_batch_keys:
                    skipped_dup += 1
                    continue

                exists = (
                    db.query(MarketPriceTrend.id)
                    .filter(MarketPriceTrend.dedupe_key == dedupe_key)
                    .first()
                )
                if exists:
                    skipped_dup += 1
                    seen_batch_keys.add(dedupe_key)
                    continue

                if validation.status == ValidationStatus.FLAGGED:
                    flagged += 1

                self._archive_raw_record(
                    db,
                    raw,
                    norm["official_source"],
                    "FLAGGED" if validation.status == ValidationStatus.FLAGGED else "PROCESSED",
                    norm.get("validation_notes"),
                )

                trend = MarketPriceTrend(
                    commodity_name=norm["commodity_name"],
                    sector=norm["sector"],
                    state=norm["state"],
                    district=norm["district"],
                    mandi_name=norm["mandi_name"],
                    variety=norm["variety"],
                    grade=norm["grade"],
                    arrival_date=norm["arrival_date"],
                    observation_date=norm["observation_date"],
                    arrival_quantity=norm["arrival_quantity"],
                    arrival_unit=norm["arrival_unit"],
                    modal_price=norm["modal_price"],
                    min_price=norm["min_price"],
                    max_price=norm["max_price"],
                    price_unit=norm["price_unit"],
                    official_source=norm["official_source"],
                    source_id=norm.get("source_id"),
                    data_quality=norm["data_quality"],
                    validation_status=norm["validation_status"],
                    validation_notes=norm.get("validation_notes"),
                    is_live=norm["is_live"],
                    dedupe_key=dedupe_key,
                    fetched_at=norm["fetched_at"],
                )
                db.add(trend)
                seen_batch_keys.add(dedupe_key)
                inserted += 1

            run.status = "SUCCESS" if rejected == 0 or inserted > 0 else "PARTIAL"
            run.records_inserted = inserted
            run.records_skipped_duplicate = skipped_dup
            run.records_flagged = flagged
            run.records_rejected = rejected
            run.completed_at = datetime.now(timezone.utc)
            if rejection_reasons:
                run.details_json = json.dumps({"rejection_samples": rejection_reasons[:10]})

            self._update_quality_report(db, run.completed_at)
            db.commit()
            db.refresh(run)
            return run
        except Exception as exc:
            db.rollback()
            logger.exception(f"[MarketIngestor] Ingestion failed: {exc}")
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

    def ingest_district(
        self,
        db: Session,
        district: Optional[str] = None,
        state: Optional[str] = None,
        commodity: Optional[str] = None,
        allow_archive_fallback: bool = False,
    ) -> IngestionRun:
        """
        Fetches market prices from data.gov.in for the target district and stores valid historical rows.
        When live API fails or is unconfigured, returns an honest run record without fabricating LIVE rows.
        """
        started = datetime.now(timezone.utc)
        try:
            records = self.fetcher.fetch_from_data_gov_api(
                district=district,
                state=state,
                commodity=commodity,
            )
            if not records and allow_archive_fallback:
                records = self.fetcher.fetch_live_mandi_prices(
                    district=district,
                    state=state,
                    commodity=commodity,
                    allow_archive_fallback=True,
                )
            if not records:
                run = IngestionRun(
                    job_name="market_ingestion",
                    status="SKIPPED",
                    started_at=started,
                    completed_at=datetime.now(timezone.utc),
                    records_fetched=0,
                    error_message="No records returned from market API (API key unconfigured or empty response).",
                    details_json=json.dumps({"district": district, "state": state}),
                )
                db.add(run)
                db.commit()
                db.refresh(run)
                return run
            return self.ingest_records(db, records, job_name="market_ingestion")
        except Exception as exc:
            run = IngestionRun(
                job_name="market_ingestion",
                status="FAILED",
                started_at=started,
                completed_at=datetime.now(timezone.utc),
                records_fetched=0,
                error_message=str(exc),
                details_json=json.dumps({"district": district, "state": state}),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return run

    @staticmethod
    def _update_quality_report(db: Session, timestamp: datetime) -> None:
        rows = (
            db.query(MarketPriceTrend)
            .filter((MarketPriceTrend.source_id.is_(None)) | (MarketPriceTrend.source_id != "demo_seed"))
            .all()
        )
        total = len(rows)
        valid_c = sum(1 for r in rows if r.validation_status == ValidationStatus.VALID.value)
        flagged_c = sum(1 for r in rows if r.validation_status == ValidationStatus.FLAGGED.value)
        rejected_c = sum(1 for r in rows if r.validation_status == ValidationStatus.REJECTED.value)
        obs_dates = [r.observation_date for r in rows if r.observation_date is not None]
        last_obs = max(obs_dates) if obs_dates else None
        has_live = any(r.data_quality == DataQuality.LIVE.value for r in rows)
        overall_q = (
            DataQuality.LIVE.value
            if has_live
            else (DataQuality.HISTORICAL.value if total > 0 else DataQuality.UNAVAILABLE.value)
        )
        db.add(
            DataQualityReport(
                dataset_type="market",
                region_key="ALL",
                data_quality=overall_q,
                total_records=total,
                valid_records=valid_c,
                flagged_records=flagged_c,
                rejected_records=rejected_c,
                last_observation_date=last_obs,
                last_successful_fetch=timestamp if total > 0 else None,
                created_at=timestamp,
            )
        )


market_ingestor = MarketIngestor()

