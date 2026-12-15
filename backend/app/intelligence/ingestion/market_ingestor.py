"""Append-oriented, idempotent, and resumable Market Price Ingestion Engine."""

from datetime import date, datetime, timezone
import hashlib
import json
import logging
import time
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.core.config import settings
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.dataset_adapters import redact_secrets
from app.intelligence.processing.normalizer import (
    build_market_dedupe_key,
    normalize_commodity_name,
    normalize_district_name,
    parse_fetched_at,
)
from app.intelligence.processing.validator import validate_market_record
from app.models.economics import MarketPriceRawRecord, MarketPriceTrend
from app.models.ingestion import DataQualityReport, IngestionCheckpoint, IngestionRun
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
        resource_id: Optional[str] = None,
    ) -> None:
        raw_payload_obj = raw.get("raw_record", raw)
        record_hash = self._hash_raw_record({
            "source": source_name,
            "resource_id": resource_id or raw.get("resource_id"),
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
                resource_id=resource_id or raw.get("resource_id"),
                record_hash=record_hash,
                raw_payload=json.dumps(raw_payload_obj, default=str, ensure_ascii=False),
                processing_status=status,
                error_detail=redact_secrets(error_detail) if error_detail else None,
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

    def _ingest_batch_into_session(
        self,
        db: Session,
        records: List[Dict[str, Any]],
        resource_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Processes records into the open SQLAlchemy session without closing/committing the outer run."""
        inserted = 0
        skipped_dup = 0
        flagged = 0
        rejected = 0
        seen_batch_keys = set()
        rejection_reasons: List[str] = []
        obs_dates: List[date] = []

        stale_hours = int(getattr(settings, "MARKET_STALE_HOURS", 48))

        for raw in records:
            source_name = str(raw.get("official_source") or raw.get("source") or "unknown_market_source")
            raw_rid = resource_id or raw.get("resource_id")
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
                self._archive_raw_record(db, raw, source_name, "REJECTED", err_txt, resource_id=raw_rid)
                continue

            norm = validation.normalized
            obs_d = norm["observation_date"]
            if obs_d is not None:
                obs_dates.append(obs_d)

            dedupe_key = build_market_dedupe_key(
                source=norm["official_source"],
                commodity=norm["commodity_name"],
                market=norm["mandi_name"],
                variety=norm.get("variety"),
                grade=norm.get("grade"),
                observation_date=obs_d,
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
                resource_id=raw_rid,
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
                observation_date=obs_d,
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

        return {
            "inserted": inserted,
            "skipped_duplicate": skipped_dup,
            "flagged": flagged,
            "rejected": rejected,
            "rejection_reasons": rejection_reasons,
            "earliest_date": min(obs_dates) if obs_dates else None,
            "latest_date": max(obs_dates) if obs_dates else None,
        }

    def ingest_records(
        self,
        db: Session,
        records: List[Dict[str, Any]],
        job_name: str = "market_ingestion",
        resource_id: Optional[str] = None,
    ) -> IngestionRun:
        """
        Validates, normalizes, archives raw payloads, and appends non-duplicate
        historical observations into market_price_trends. Never overwrites existing dates.
        """
        run = IngestionRun(
            job_name=job_name,
            resource_id=resource_id,
            status="RUNNING",
            started_at=datetime.now(timezone.utc),
            pages_processed=1 if records else 0,
            records_fetched=len(records),
        )
        db.add(run)
        db.flush()

        try:
            stats = self._ingest_batch_into_session(db, records, resource_id=resource_id)
            run.status = "SUCCESS" if (stats["rejected"] == 0 or stats["inserted"] > 0) else "PARTIAL"
            run.records_inserted = stats["inserted"]
            run.records_skipped_duplicate = stats["skipped_duplicate"]
            run.records_flagged = stats["flagged"]
            run.records_rejected = stats["rejected"]
            run.earliest_observation_date = stats["earliest_date"]
            run.latest_observation_date = stats["latest_date"]
            run.completed_at = datetime.now(timezone.utc)
            if stats["rejection_reasons"]:
                run.details_json = json.dumps({"rejection_samples": stats["rejection_reasons"][:10]})

            self._update_quality_report(db, run.completed_at)
            db.commit()
            db.refresh(run)
            return run
        except Exception as exc:
            db.rollback()
            err = redact_secrets(str(exc), [self.fetcher._effective_api_key()])
            logger.exception(f"[MarketIngestor] Ingestion failed: {err}")
            failed_run = IngestionRun(
                job_name=job_name,
                resource_id=resource_id,
                status="FAILED",
                started_at=run.started_at,
                completed_at=datetime.now(timezone.utc),
                records_fetched=len(records),
                error_message=err,
            )
            db.add(failed_run)
            db.commit()
            db.refresh(failed_run)
            return failed_run

    def dry_run_data_gov(
        self,
        db: Session,
        state: Optional[str] = None,
        district: Optional[str] = None,
        commodity: Optional[str] = None,
        arrival_date: Optional[str] = None,
        page_size: Optional[int] = None,
        max_pages: Optional[int] = None,
        sample_limit: int = 5,
    ) -> Dict[str, Any]:
        """
        Read-only dry run: fetches records from data.gov.in, runs normalization,
        validation, and deduplication against DB + batch keys WITHOUT writing to the DB.
        """
        eff_page_size = int(page_size or getattr(settings, "DATA_GOV_IN_PAGE_SIZE", 100))
        eff_max_pages = int(max_pages or getattr(settings, "DATA_GOV_IN_MAX_PAGES", 25))
        stale_hours = int(getattr(settings, "MARKET_STALE_HOURS", 48))

        offset = 0
        pages_scanned = 0
        all_records: List[Dict[str, Any]] = []
        api_total: Optional[int] = None
        last_err: Optional[str] = None

        for _ in range(eff_max_pages):
            page = self.fetcher.fetch_page(
                offset=offset,
                limit=eff_page_size,
                district=district,
                state=state,
                commodity=commodity,
                arrival_date=arrival_date,
                exact_filters=True,
            )
            if page["status"] != "ok":
                last_err = page.get("error_message")
                break
            pages_scanned += 1
            if api_total is None:
                api_total = page.get("total")
            batch = page.get("records", [])
            if not batch:
                break
            all_records.extend(batch)
            offset += len(batch)
            if not page.get("has_more"):
                break

        seen_batch_keys = set()
        valid_count = 0
        flagged_count = 0
        rejected_count = 0
        duplicate_count = 0
        rejection_reasons: List[str] = []
        duplicate_samples: List[Dict[str, Any]] = []
        sample_normalized: List[Dict[str, Any]] = []
        obs_dates: List[date] = []

        for raw in all_records:
            raw_obj = raw.get("raw_record", {}) if isinstance(raw.get("raw_record"), dict) else {}
            validation = validate_market_record(raw, stale_hours=stale_hours)
            if validation.status == ValidationStatus.REJECTED or validation.normalized is None:
                rejected_count += 1
                rejection_reasons.append("; ".join(validation.reasons))
                continue

            norm = validation.normalized
            obs_d = norm["observation_date"]
            if obs_d is not None:
                obs_dates.append(obs_d)

            dedupe_key = build_market_dedupe_key(
                source=norm["official_source"],
                commodity=norm["commodity_name"],
                market=norm["mandi_name"],
                variety=norm.get("variety"),
                grade=norm.get("grade"),
                observation_date=obs_d,
            )
            exists_in_db = (
                db.query(MarketPriceTrend.id)
                .filter(MarketPriceTrend.dedupe_key == dedupe_key)
                .first()
                is not None
            )
            if dedupe_key in seen_batch_keys or exists_in_db:
                duplicate_count += 1
                if len(duplicate_samples) < 5:
                    duplicate_samples.append({
                        "mandi_name": norm["mandi_name"],
                        "commodity_name": norm["commodity_name"],
                        "variety": norm.get("variety"),
                        "grade": norm.get("grade"),
                        "observation_date": obs_d.isoformat(),
                    })
                continue

            seen_batch_keys.add(dedupe_key)
            if validation.status == ValidationStatus.FLAGGED:
                flagged_count += 1
            else:
                valid_count += 1

            if len(sample_normalized) < sample_limit:
                sample_normalized.append({
                    "source_state": raw_obj.get("state") or raw.get("state"),
                    "source_district": raw_obj.get("district") or raw.get("district"),
                    "state": norm["state"],
                    "district": norm["district"],
                    "mandi_name": norm["mandi_name"],
                    "commodity_name": norm["commodity_name"],
                    "variety": norm.get("variety"),
                    "grade": norm.get("grade"),
                    "observation_date": obs_d.isoformat(),
                    "min_price": float(norm["min_price"]),
                    "modal_price": float(norm["modal_price"]),
                    "max_price": float(norm["max_price"]),
                    "price_unit": norm["price_unit"],
                    "data_quality": norm["data_quality"],
                    "validation_status": norm["validation_status"],
                    "dedupe_key": dedupe_key,
                })

        total_fetched = len(all_records)
        accounted = valid_count + flagged_count + rejected_count + duplicate_count
        return {
            "dry_run": True,
            "status": "ok" if last_err is None else "error",
            "error_message": last_err,
            "api_total": api_total,
            "pages_scanned": pages_scanned,
            "records_fetched": total_fetched,
            "valid": valid_count,
            "flagged": flagged_count,
            "rejected": rejected_count,
            "duplicates": duplicate_count,
            "would_insert": valid_count + flagged_count,
            "all_records_accounted_for": (accounted == total_fetched),
            "earliest_observation_date": min(obs_dates).isoformat() if obs_dates else None,
            "latest_observation_date": max(obs_dates).isoformat() if obs_dates else None,
            "rejection_reasons": rejection_reasons[:10],
            "duplicate_samples": duplicate_samples,
            "sample_normalized": sample_normalized,
        }

    def ingest_paginated_from_data_gov(
        self,
        db: Session,
        state: Optional[str] = None,
        district: Optional[str] = None,
        commodity: Optional[str] = None,
        arrival_date: Optional[str] = None,
        page_size: Optional[int] = None,
        max_pages: Optional[int] = None,
        resume: bool = True,
        reset_checkpoint: bool = False,
        rate_limit_delay: Optional[float] = None,
    ) -> IngestionRun:
        """
        Resumable paginated ingestion from data.gov.in API.
        Commits each page incrementally with an IngestionCheckpoint so interrupted runs resume safely.
        """
        resource_id = self.fetcher._effective_resource_id()
        eff_page_size = int(page_size or getattr(settings, "DATA_GOV_IN_PAGE_SIZE", 100))
        eff_max_pages = int(max_pages or getattr(settings, "DATA_GOV_IN_MAX_PAGES", 25))
        delay_sec = float(
            rate_limit_delay if rate_limit_delay is not None else getattr(settings, "DATA_GOV_IN_RATE_LIMIT_DELAY_SECONDS", 0.25)
        )
        source_key = f"data_gov_in:{resource_id or 'unconfigured'}:{state or 'ALL'}:{district or 'ALL'}:{commodity or 'ALL'}"

        started = datetime.now(timezone.utc)
        checkpoint = (
            db.query(IngestionCheckpoint)
            .filter(IngestionCheckpoint.source_key == source_key)
            .first()
        )
        if checkpoint is None:
            checkpoint = IngestionCheckpoint(
                source_key=source_key,
                resource_id=resource_id or "unconfigured",
                next_offset=0,
                page_size=eff_page_size,
                pages_processed=0,
                last_status="IDLE",
            )
            db.add(checkpoint)
            db.flush()

        if reset_checkpoint or not resume or checkpoint.last_status == "COMPLETED":
            offset = 0
            checkpoint.pages_processed = 0
        else:
            offset = max(0, int(checkpoint.next_offset or 0))

        checkpoint.page_size = eff_page_size
        checkpoint.last_status = "IN_PROGRESS"
        checkpoint.last_error = None
        checkpoint.updated_at = started

        run = IngestionRun(
            job_name="data_gov_in_paginated_ingestion",
            resource_id=resource_id or None,
            status="RUNNING",
            started_at=started,
        )
        db.add(run)
        db.commit()
        db.refresh(run)

        total_fetched = 0
        total_inserted = 0
        total_skipped_dup = 0
        total_flagged = 0
        total_rejected = 0
        pages_done = 0
        all_earliest: Optional[date] = None
        all_latest: Optional[date] = None
        rejection_samples: List[str] = []
        discovered_fields: List[str] = []

        for page_idx in range(eff_max_pages):
            if page_idx > 0 and delay_sec > 0:
                time.sleep(delay_sec)

            page = self.fetcher.fetch_page(
                offset=offset,
                limit=eff_page_size,
                district=district,
                state=state,
                commodity=commodity,
                arrival_date=arrival_date,
            )

            if page["status"] == "skipped":
                run.status = "SKIPPED"
                run.error_message = page["error_message"]
                run.completed_at = datetime.now(timezone.utc)
                checkpoint.last_status = "IDLE"
                checkpoint.last_error = page["error_message"]
                checkpoint.updated_at = run.completed_at
                db.commit()
                db.refresh(run)
                return run

            if page["status"] == "error":
                err_msg = redact_secrets(page["error_message"], [self.fetcher._effective_api_key()])
                checkpoint.next_offset = offset
                checkpoint.last_status = "INTERRUPTED" if pages_done > 0 else "FAILED"
                checkpoint.last_error = err_msg
                checkpoint.updated_at = datetime.now(timezone.utc)

                run.status = "PARTIAL" if total_inserted > 0 else "FAILED"
                run.pages_processed = pages_done
                run.records_fetched = total_fetched
                run.records_inserted = total_inserted
                run.records_skipped_duplicate = total_skipped_dup
                run.records_flagged = total_flagged
                run.records_rejected = total_rejected
                run.earliest_observation_date = all_earliest
                run.latest_observation_date = all_latest
                run.error_message = err_msg
                run.completed_at = datetime.now(timezone.utc)
                run.details_json = json.dumps({
                    "checkpoint_source_key": source_key,
                    "resume_offset": offset,
                    "http_status": page["http_status"],
                    "error_type": page["error_type"],
                })
                if total_inserted > 0:
                    self._update_quality_report(db, run.completed_at)
                db.commit()
                db.refresh(run)
                return run

            if not discovered_fields and page["discovered_fields"]:
                discovered_fields = page["discovered_fields"]

            records = page["records"]
            if page["total"] is not None:
                checkpoint.total_remote_records = page["total"]

            if not records:
                checkpoint.last_status = "COMPLETED"
                checkpoint.next_offset = offset
                checkpoint.updated_at = datetime.now(timezone.utc)
                break

            stats = self._ingest_batch_into_session(db, records, resource_id=resource_id)
            pages_done += 1
            total_fetched += len(records)
            total_inserted += stats["inserted"]
            total_skipped_dup += stats["skipped_duplicate"]
            total_flagged += stats["flagged"]
            total_rejected += stats["rejected"]
            rejection_samples.extend(stats["rejection_reasons"][:5])

            if stats["earliest_date"] is not None:
                if all_earliest is None or stats["earliest_date"] < all_earliest:
                    all_earliest = stats["earliest_date"]
                if checkpoint.earliest_observation_date is None or stats["earliest_date"] < checkpoint.earliest_observation_date:
                    checkpoint.earliest_observation_date = stats["earliest_date"]
            if stats["latest_date"] is not None:
                if all_latest is None or stats["latest_date"] > all_latest:
                    all_latest = stats["latest_date"]
                if checkpoint.latest_observation_date is None or stats["latest_date"] > checkpoint.latest_observation_date:
                    checkpoint.latest_observation_date = stats["latest_date"]

            offset += len(records)
            checkpoint.next_offset = offset
            checkpoint.pages_processed = (checkpoint.pages_processed or 0) + 1
            checkpoint.updated_at = datetime.now(timezone.utc)

            if not page["has_more"]:
                checkpoint.last_status = "COMPLETED"
                db.commit()
                break

            # Save intermediate page progress cleanly so interruption never loses committed pages
            checkpoint.last_status = "INTERRUPTED"
            db.commit()

        else:
            # Stopped cleanly at max_pages boundary; checkpoint retains next_offset for resumption
            checkpoint.last_status = "INTERRUPTED"

        now = datetime.now(timezone.utc)
        if total_fetched == 0:
            run.status = "SKIPPED"
            run.error_message = "API returned 0 records for specified filters."
        elif total_rejected > 0 and total_inserted == 0 and total_skipped_dup == 0:
            run.status = "PARTIAL"
        else:
            run.status = "SUCCESS"

        run.pages_processed = pages_done
        run.records_fetched = total_fetched
        run.records_inserted = total_inserted
        run.records_skipped_duplicate = total_skipped_dup
        run.records_flagged = total_flagged
        run.records_rejected = total_rejected
        run.earliest_observation_date = all_earliest
        run.latest_observation_date = all_latest
        run.completed_at = now
        run.details_json = json.dumps({
            "checkpoint_source_key": source_key,
            "checkpoint_status": checkpoint.last_status,
            "next_offset": checkpoint.next_offset,
            "discovered_fields": discovered_fields,
            "rejection_samples": rejection_samples[:10],
        })
        if total_inserted > 0 or total_skipped_dup > 0:
            self._update_quality_report(db, now)
        db.commit()
        db.refresh(run)
        return run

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
        resource_id = self.fetcher._effective_resource_id()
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
                    resource_id=resource_id or None,
                    status="SKIPPED",
                    started_at=started,
                    completed_at=datetime.now(timezone.utc),
                    pages_processed=0,
                    records_fetched=0,
                    error_message="No records returned from market API (API key unconfigured or empty response).",
                    details_json=json.dumps({"district": district, "state": state}),
                )
                db.add(run)
                db.commit()
                db.refresh(run)
                return run
            return self.ingest_records(db, records, job_name="market_ingestion", resource_id=resource_id)
        except Exception as exc:
            err = redact_secrets(str(exc), [self.fetcher._effective_api_key()])
            run = IngestionRun(
                job_name="market_ingestion",
                resource_id=resource_id or None,
                status="FAILED",
                started_at=started,
                completed_at=datetime.now(timezone.utc),
                pages_processed=0,
                records_fetched=0,
                error_message=err,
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

    def ingest_historical_csv(
        self,
        db: Session,
        csv_path: str,
        source_name: str = "AGMARKNET Historical Export",
    ) -> IngestionRun:
        """Ingests historical AGMARKNET/official market CSV rows with arrival quantities preserved."""
        import csv

        with open(csv_path, "r", encoding="utf-8-sig") as fp:
            reader = csv.DictReader(fp)
            rows: List[Dict[str, Any]] = []
            skipped_summary_rows = 0
            for row in reader:
                record_type = (row.get("Record_Type") or row.get("record_type") or "").strip().lower()
                # National aggregate "Season Report" rows in combined AGMARKNET exports carry
                # yearly MSP/Kharif/Rabi totals without district, mandi, or daily date; skip cleanly.
                if record_type and record_type != "daily mandi price":
                    skipped_summary_rows += 1
                    continue
                mapped = self.fetcher.adapter.map_record(
                    row,
                    fetched_at=datetime.now(timezone.utc),
                    resource_id="historical_csv",
                )
                mapped["official_source"] = (row.get("official_source") or "").strip() or source_name
                mapped["is_live"] = False
                mapped["data_quality"] = DataQuality.HISTORICAL.value
                rows.append(mapped)
        run = self.ingest_records(
            db,
            rows,
            job_name="market_historical_csv_ingestion",
            resource_id="historical_csv",
        )
        if skipped_summary_rows > 0:
            details: Dict[str, Any] = {}
            if run.details_json:
                try:
                    details = json.loads(run.details_json)
                except Exception:
                    details = {}
            details["skipped_summary_rows"] = skipped_summary_rows
            run.details_json = json.dumps(details)
            db.commit()
            db.refresh(run)
        return run


market_ingestor = MarketIngestor()
