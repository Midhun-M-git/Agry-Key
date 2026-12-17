"""Append-oriented verified cultivation cost ingestion engine."""

import csv
from datetime import datetime, timezone
import logging
import os
from typing import Any, Dict, List, Optional
from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.processing.normalizer import build_cost_dedupe_key
from app.intelligence.processing.validator import validate_cost_record
from app.models.economics import CultivationCostRecord
from app.models.ingestion import DataQualityReport, IngestionRun

logger = logging.getLogger(__name__)


class CostIngestor:
    """Ingests verified cultivation cost entries without inventing missing costs or overwriting history."""

    def ingest_records(
        self,
        db: Session,
        records: List[Dict[str, Any]],
        job_name: str = "cost_ingestion",
        require_state: bool = False,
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
            for raw in records:
                if require_state and not (raw.get("state") or "").strip():
                    rejected += 1
                    continue
                res = validate_cost_record(raw)
                if res.status == ValidationStatus.REJECTED or res.normalized is None:
                    rejected += 1
                    continue
                norm = res.normalized
                dedupe_key = build_cost_dedupe_key(
                    crop=norm["crop"],
                    cost_category=norm["cost_category"],
                    unit=norm["unit"],
                    district=norm["district"],
                    effective_date=norm["effective_date"],
                    effective_from=norm["effective_from"],
                    effective_to=norm["effective_to"],
                    source=norm["source"],
                    season=norm.get("season"),
                )
                if dedupe_key in seen_keys:
                    skipped_dup += 1
                    continue

                exists = (
                    db.query(CultivationCostRecord.id)
                    .filter(CultivationCostRecord.dedupe_key == dedupe_key)
                    .first()
                )
                if exists:
                    skipped_dup += 1
                    seen_keys.add(dedupe_key)
                    continue

                if res.status == ValidationStatus.FLAGGED:
                    flagged += 1

                db.add(
                    CultivationCostRecord(
                        crop=norm["crop"],
                        cost_category=norm["cost_category"],
                        amount=norm["amount"],
                        unit=norm["unit"],
                        state=norm["state"],
                        district=norm["district"],
                        season=norm.get("season"),
                        effective_date=norm["effective_date"],
                        effective_from=norm["effective_from"],
                        effective_to=norm["effective_to"],
                        source=norm["source"],
                        data_quality=norm["data_quality"],
                        validation_status=norm["validation_status"],
                        validation_notes=norm["validation_notes"],
                        dedupe_key=dedupe_key,
                        fetched_at=norm["fetched_at"],
                    )
                )
                seen_keys.add(dedupe_key)
                inserted += 1

            now = datetime.now(timezone.utc)
            run.status = "SUCCESS" if (inserted > 0 or skipped_dup > 0) else ("SKIPPED" if len(records) == 0 else "PARTIAL")
            run.records_inserted = inserted
            run.records_skipped_duplicate = skipped_dup
            run.records_flagged = flagged
            run.records_rejected = rejected
            run.completed_at = now

            total = db.query(CultivationCostRecord).count()
            valid_c = db.query(CultivationCostRecord).filter(CultivationCostRecord.validation_status == ValidationStatus.VALID.value).count()
            flagged_c = db.query(CultivationCostRecord).filter(CultivationCostRecord.validation_status == ValidationStatus.FLAGGED.value).count()
            latest_eff = db.query(CultivationCostRecord.effective_date).order_by(CultivationCostRecord.effective_date.desc()).first()

            db.add(
                DataQualityReport(
                    dataset_type="cost",
                    region_key="ALL",
                    data_quality=DataQuality.HISTORICAL.value if total > 0 else DataQuality.UNAVAILABLE.value,
                    total_records=total,
                    valid_records=valid_c,
                    flagged_records=flagged_c,
                    rejected_records=rejected,
                    last_observation_date=latest_eff[0] if latest_eff else None,
                    last_successful_fetch=now if total > 0 else None,
                    created_at=now,
                )
            )
            db.commit()
            db.refresh(run)
            return run
        except Exception as exc:
            db.rollback()
            logger.exception(f"[CostIngestor] Failed: {exc}")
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

    def ingest_from_csv(self, db: Session, csv_path: Optional[str] = None) -> IngestionRun:
        if not csv_path or not os.path.exists(csv_path):
            run = IngestionRun(
                job_name="cost_ingestion",
                status="SKIPPED",
                started_at=datetime.now(timezone.utc),
                completed_at=datetime.now(timezone.utc),
                error_message="No verified cultivation cost CSV provided or file missing; missing costs remain unavailable.",
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return run

        with open(csv_path, mode="r", encoding="utf-8-sig") as f:
            fetched = datetime.now(timezone.utc)
            rows = list(csv.DictReader(f))
            for row in rows:
                if not row.get("fetched_at"):
                    row["fetched_at"] = fetched
        return self.ingest_records(db, rows, job_name="cost_ingestion", require_state=True)


cost_ingestor = CostIngestor()

