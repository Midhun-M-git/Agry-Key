"""Unified Ingestion Framework: source adapter contract, bounded retry, and run telemetry."""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import logging
import time
from typing import Any, Callable, Dict, List, Optional, Tuple, TypeVar

from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality, ValidationStatus
from app.models.ingestion import DataQualityReport, IngestionRun

logger = logging.getLogger(__name__)
T = TypeVar("T")


@dataclass(frozen=True)
class SourceAdapterMetadata:
    """Standard metadata contract required from every external/file data adapter."""

    source_id: str
    dataset_id: str
    geographic_coverage: str
    supported_date_range: str
    unit_metadata: Dict[str, str]
    provenance: str
    availability_status: str  # AVAILABLE, PORTAL_ONLY, REQUIRES_API_KEY, UNAVAILABLE


class BaseSourceAdapter(ABC):
    """Common interface implemented by source-specific agricultural adapters."""

    @abstractmethod
    def get_metadata(self) -> SourceAdapterMetadata:
        """Return source provenance, coverage, unit, and availability metadata."""

    @abstractmethod
    def parse_record(self, raw: Dict[str, Any], fetched_at: datetime) -> Dict[str, Any]:
        """Convert a single raw source record into canonical dictionary fields."""


def retry_with_backoff(
    fn: Callable[[], T],
    max_retries: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 8.0,
    retryable_exceptions: Tuple[type, ...] = (Exception,),
) -> T:
    """Execute `fn` with bounded exponential backoff."""
    last_exc: Optional[Exception] = None
    attempts = max(1, max_retries)
    for attempt in range(attempts):
        try:
            return fn()
        except retryable_exceptions as exc:
            last_exc = exc
            if attempt >= attempts - 1:
                break
            delay = min(max_delay, base_delay * (2 ** attempt))
            logger.warning(f"[UnifiedIngestion] Attempt {attempt + 1}/{attempts} failed ({exc}); retrying in {delay:.1f}s")
            time.sleep(delay)
    assert last_exc is not None
    raise last_exc


def build_stable_dedupe_key(*parts: Any) -> str:
    """Build a deterministic SHA-256 deduplication key from normalized canonical fields."""
    joined = "|".join("" if p is None else str(p).strip().lower() for p in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def record_ingestion_summary(
    db: Session,
    *,
    job_name: str,
    dataset_type: str,
    resource_id: Optional[str],
    started_at: datetime,
    fetched: int,
    inserted: int,
    skipped_dup: int,
    flagged: int,
    rejected: int,
    total_table_records: int,
    valid_table_records: int,
    flagged_table_records: int,
    earliest_date: Any = None,
    latest_date: Any = None,
    region_key: str = "ALL",
    data_quality: str = DataQuality.HISTORICAL.value,
    error_message: Optional[str] = None,
) -> IngestionRun:
    """Persist standardized IngestionRun + DataQualityReport telemetry."""
    now = datetime.now(timezone.utc)
    if error_message:
        status = "FAILED"
    elif fetched == 0:
        status = "SKIPPED"
    elif inserted > 0 or skipped_dup > 0:
        status = "SUCCESS"
    else:
        status = "PARTIAL"

    run = IngestionRun(
        job_name=job_name,
        resource_id=resource_id,
        status=status,
        started_at=started_at,
        completed_at=now,
        records_fetched=fetched,
        records_inserted=inserted,
        records_skipped_duplicate=skipped_dup,
        records_flagged=flagged,
        records_rejected=rejected,
        earliest_observation_date=earliest_date,
        latest_observation_date=latest_date,
        error_message=error_message,
    )
    db.add(run)

    dq_report = DataQualityReport(
        dataset_type=dataset_type,
        region_key=region_key,
        data_quality=data_quality if total_table_records > 0 else DataQuality.UNAVAILABLE.value,
        total_records=total_table_records,
        valid_records=valid_table_records,
        flagged_records=flagged_table_records,
        rejected_records=rejected,
        last_observation_date=latest_date,
        last_successful_fetch=now if status in ("SUCCESS", "PARTIAL") and total_table_records > 0 else None,
        created_at=now,
    )
    db.add(dq_report)
    db.commit()
    db.refresh(run)
    return run
