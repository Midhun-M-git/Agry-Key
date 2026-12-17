"""Government Crop Production & Yield Statistics Importer (DES Kerala / DESAGRI / UPAg)."""

import csv
from datetime import datetime, timezone
import logging
import math
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.base_ingestor import (
    BaseSourceAdapter,
    SourceAdapterMetadata,
    build_stable_dedupe_key,
    record_ingestion_summary,
)
from app.intelligence.processing.normalizer import (
    normalize_commodity_name,
    normalize_district_name,
    normalize_state_name,
    parse_observation_date,
)
from app.models.economics import DistrictCropProduction

logger = logging.getLogger(__name__)


class CropProductionCsvAdapter(BaseSourceAdapter):
    """Parses district-season-year crop area, production, and yield CSV/dict records."""

    def get_metadata(self) -> SourceAdapterMetadata:
        return SourceAdapterMetadata(
            source_id="govt_crop_production_csv",
            dataset_id="district_crop_productions",
            geographic_coverage="State / District",
            supported_date_range="Seasonal / Agricultural Year",
            unit_metadata={
                "cultivated_area": "hectare",
                "production": "tonnes",
                "yield": "tonnes/hectare",
            },
            provenance="DES Kerala / DESAGRI / UPAg Official Statistics",
            availability_status="AVAILABLE",
        )

    @staticmethod
    def _to_float(val: Any) -> Optional[float]:
        if val is None or val == "":
            return None
        try:
            f = float(str(val).replace(",", "").strip())
            return f if math.isfinite(f) else None
        except (TypeError, ValueError):
            return None

    def parse_record(self, raw: Dict[str, Any], fetched_at: datetime) -> Dict[str, Any]:
        area = self._to_float(raw.get("cultivated_area_ha") or raw.get("area_ha") or raw.get("area"))
        prod = self._to_float(raw.get("production_tonnes") or raw.get("production"))
        rep_yield = self._to_float(raw.get("reported_yield_t_ha") or raw.get("yield_t_ha") or raw.get("yield"))
        return {
            "state": normalize_state_name(raw.get("state") or "Kerala"),
            "district": normalize_district_name(raw.get("district")),
            "crop_name": normalize_commodity_name(raw.get("crop_name") or raw.get("crop")),
            "season": str(raw.get("season") or "ANNUAL").strip().upper(),
            "agricultural_year": str(raw.get("agricultural_year") or raw.get("year") or "").strip(),
            "cultivated_area_ha": area,
            "production_tonnes": prod,
            "reported_yield_t_ha": rep_yield,
            "official_source": str(raw.get("official_source") or raw.get("source") or "DES / DESAGRI").strip(),
            "source_record_id": str(raw.get("source_record_id")).strip() if raw.get("source_record_id") else None,
            "publication_date": parse_observation_date(raw.get("publication_date")),
            "fetched_at": fetched_at,
        }


class ProductionIngestor:
    """Validates and ingests official district-level crop area, production, and yield records."""

    def __init__(self, adapter: Optional[CropProductionCsvAdapter] = None):
        self.adapter = adapter or CropProductionCsvAdapter()

    def ingest_records(
        self,
        db: Session,
        records: List[Dict[str, Any]],
        job_name: str = "production_ingestion",
        require_provenance: bool = False,
    ) -> Any:
        started_at = datetime.now(timezone.utc)
        inserted = skipped_dup = flagged = rejected = 0
        # Fetch existing identifiers once per bulk source instead of a query per row.
        seen_keys = set()
        sources = {str(r.get("official_source") or "").strip() for r in records}
        bulk_source = next(iter(sources)) if len(sources) == 1 and len(records) > 100 else None
        if bulk_source:
            seen_keys.update(key for (key,) in db.query(DistrictCropProduction.dedupe_key)
                             .filter_by(official_source=bulk_source))
        pub_dates = []

        for raw in records:
            norm = self.adapter.parse_record(raw, started_at)
            if require_provenance and (
                not (raw.get("state") or "").strip()
                or not (raw.get("official_source") or raw.get("source") or "").strip()
                or not norm["publication_date"]
                or not (raw.get("season") or "").strip()
            ):
                rejected += 1
                continue
            area = norm["cultivated_area_ha"]
            prod = norm["production_tonnes"]
            if (
                not norm["state"]
                or not norm["district"]
                or not norm["crop_name"]
                or not norm["agricultural_year"]
                or area is None
                or prod is None
                or area <= 0
                or prod < 0
            ):
                rejected += 1
                continue

            calc_yield = round(prod / area, 4)
            notes = []
            val_status = ValidationStatus.VALID.value

            # Guard against impossible agricultural yields (>150 t/ha even for sugarcane)
            if calc_yield > 150.0:
                rejected += 1
                continue
            if norm["reported_yield_t_ha"] is not None and norm["reported_yield_t_ha"] > 0:
                rel_diff = abs(calc_yield - norm["reported_yield_t_ha"]) / norm["reported_yield_t_ha"]
                if rel_diff > 0.15:
                    val_status = ValidationStatus.FLAGGED.value
                    notes.append(
                        f"Calculated yield ({calc_yield:.2f} t/ha) differs >15% from reported ({norm['reported_yield_t_ha']:.2f} t/ha)"
                    )
                    flagged += 1

            dedupe_key = build_stable_dedupe_key(
                norm["state"],
                norm["district"],
                norm["crop_name"],
                norm["season"],
                norm["agricultural_year"],
                norm["official_source"],
            )
            if dedupe_key in seen_keys:
                skipped_dup += 1
                continue

            exists = not bulk_source and (
                db.query(DistrictCropProduction.id)
                .filter(DistrictCropProduction.dedupe_key == dedupe_key)
                .first()
            )
            if exists:
                skipped_dup += 1
                seen_keys.add(dedupe_key)
                continue

            db.add(
                DistrictCropProduction(
                    state=norm["state"],
                    district=norm["district"],
                    crop_name=norm["crop_name"],
                    season=norm["season"],
                    agricultural_year=norm["agricultural_year"],
                    cultivated_area_ha=area,
                    production_tonnes=prod,
                    reported_yield_t_ha=norm["reported_yield_t_ha"],
                    calculated_yield_t_ha=calc_yield,
                    yield_unit="tonnes/hectare",
                    official_source=norm["official_source"],
                    source_record_id=norm["source_record_id"],
                    publication_date=norm["publication_date"],
                    data_quality=DataQuality.HISTORICAL.value,
                    validation_status=val_status,
                    validation_notes="; ".join(notes) if notes else None,
                    dedupe_key=dedupe_key,
                    fetched_at=started_at,
                )
            )
            seen_keys.add(dedupe_key)
            inserted += 1
            if norm["publication_date"]:
                pub_dates.append(norm["publication_date"])

        db.flush()
        total = db.query(DistrictCropProduction).count()
        valid_c = db.query(DistrictCropProduction).filter(
            DistrictCropProduction.validation_status == ValidationStatus.VALID.value
        ).count()
        flagged_c = db.query(DistrictCropProduction).filter(
            DistrictCropProduction.validation_status == ValidationStatus.FLAGGED.value
        ).count()

        return record_ingestion_summary(
            db,
            job_name=job_name,
            dataset_type="crop_production",
            resource_id="govt_crop_production_csv",
            started_at=started_at,
            fetched=len(records),
            inserted=inserted,
            skipped_dup=skipped_dup,
            flagged=flagged,
            rejected=rejected,
            total_table_records=total,
            valid_table_records=valid_c,
            flagged_table_records=flagged_c,
            earliest_date=min(pub_dates) if pub_dates else None,
            latest_date=max(pub_dates) if pub_dates else None,
        )

    def ingest_from_csv(self, db: Session, csv_path: str) -> Any:
        with open(csv_path, "r", encoding="utf-8-sig") as fp:
            rows = list(csv.DictReader(fp))
        return self.ingest_records(db, rows, job_name="production_csv_ingestion", require_provenance=True)


production_ingestor = ProductionIngestor()
