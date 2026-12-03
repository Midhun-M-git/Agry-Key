"""Crop suitability and cost benchmark data loader.

Loads agro-climatic suitability benchmarks and input cost templates from CSV files.
Strictly parses verified records from provided CSV files; does not invent or fabricate rows.
"""

import csv
import logging
import os
from decimal import Decimal
from typing import Dict, Any, Optional
from sqlalchemy.orm import Session

from app.models.economics import CropSuitability, CropCost

logger = logging.getLogger(__name__)


def load_crop_suitability_and_costs(
    db: Session,
    suitability_csv_path: Optional[str] = None,
    costs_csv_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Parses and loads crop suitability and input cost records into database tables.
    If CSV files are empty (headers only), loads 0 rows and reports status truthfully.
    """
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    suitability_path = suitability_csv_path or os.path.join(base_dir, "data", "crop_suitability_template.csv")
    costs_path = costs_csv_path or os.path.join(base_dir, "data", "crop_costs_template.csv")

    suitability_count = 0
    costs_count = 0

    if os.path.exists(suitability_path):
        with open(suitability_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row or not row.get("crop_name"):
                    continue
                crop_name = row["crop_name"].strip()
                state = row.get("state", "").strip()
                district = row.get("district", "").strip()
                soil_type = row.get("soil_type", "").strip()
                water_source = row.get("water_source", "").strip()
                min_ph = Decimal(str(row["min_ph"])) if row.get("min_ph") else None
                max_ph = Decimal(str(row["max_ph"])) if row.get("max_ph") else None
                growing_season = row.get("growing_season", "").strip() or None
                source_reference = row.get("source_reference", "").strip() or None

                record = CropSuitability(
                    crop_name=crop_name,
                    state=state,
                    district=district,
                    soil_type=soil_type,
                    water_source=water_source,
                    min_ph=min_ph,
                    max_ph=max_ph,
                    growing_season=growing_season,
                    source_reference=source_reference,
                )
                db.add(record)
                suitability_count += 1

    if os.path.exists(costs_path):
        with open(costs_path, mode="r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                if not row or not row.get("crop_name"):
                    continue
                crop_name = row["crop_name"].strip()
                state = row.get("state", "").strip()
                district = row.get("district", "").strip()
                seed_cost = Decimal(str(row.get("seed_cost_per_acre", "0") or "0"))
                fert_cost = Decimal(str(row.get("fertilizer_cost_per_acre", "0") or "0"))
                labor_cost = Decimal(str(row.get("labor_cost_per_acre", "0") or "0"))
                irrig_cost = Decimal(str(row.get("irrigation_cost_per_acre", "0") or "0"))
                expected_yield = Decimal(str(row.get("expected_yield_quintals_per_acre", "0") or "0"))
                source_reference = row.get("source_reference", "").strip() or None

                cost_record = CropCost(
                    crop_name=crop_name,
                    state=state,
                    district=district,
                    seed_cost_per_acre=seed_cost,
                    fertilizer_cost_per_acre=fert_cost,
                    labor_cost_per_acre=labor_cost,
                    irrigation_cost_per_acre=irrig_cost,
                    expected_yield_quintals_per_acre=expected_yield,
                    source_reference=source_reference,
                )
                db.add(cost_record)
                costs_count += 1

    if suitability_count > 0 or costs_count > 0:
        db.commit()

    logger.info(
        f"Crop data loading complete: {suitability_count} suitability records, {costs_count} cost records loaded."
    )
    return {
        "status": "success",
        "suitability_loaded": suitability_count,
        "costs_loaded": costs_count,
    }

