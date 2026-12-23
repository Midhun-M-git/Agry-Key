"""Import the public Kerala DES annual district series. Preview unless --apply."""
import argparse
from collections import Counter
import csv
from datetime import date
import hashlib
import html
import io
import json
import math
import re

import httpx

from app.core.database import SessionLocal
from app.intelligence.ingestion.production_ingestor import production_ingestor

CATALOG = "https://www.ecostat.kerala.gov.in/dataset/28"
EXPORT = "https://www.ecostat.kerala.gov.in/dataset-download/28"

# Reviewed mass-based series. Coconut and Jack are reported in million nuts.
METRIC_CROPS = frozenset({
    "Paddy", "Banana", "Tapioca", "Ginger", "Plantain", "Cashew",
    "Arecanut", "Pepper", "Rubber", "Cocoa", "Pineapple", "Pappaya",
    "Mango", "Turmeric", "Cardamom", "Tea", "Coffee", "Cloves",
    "Nutmeg", "Betel leaves",
})


def prepare(payload, version):
    rows = list(csv.DictReader(io.StringIO(payload.decode("utf-8-sig"))))
    keys = Counter((r["District"], r["Crop"], r["Agriculture Year"]) for r in rows)
    counts = Counter()
    digest = hashlib.sha256(payload).hexdigest()
    records = []
    for r in rows:
        district, crop, year = r["District"], r["Crop"], r["Agriculture Year"]
        if crop not in METRIC_CROPS:
            counts["outside_scope"] += 1
            continue
        if keys[district, crop, year] != 1 or not district or not re.fullmatch(r"\d{4}-\d{2}", year):
            counts["ambiguous_key"] += 1
            continue
        if (r["Area Unit"], r["Production Unit"], r["Productivity Unit"]) != ("Hectare", "MT", "Kg/ Hectare"):
            counts["unsupported_units"] += 1
            continue
        try:
            area, production, kg_ha = (float(r[k]) for k in ("Area", "Production", "Productivity"))
            if not all(math.isfinite(x) and x > 0 for x in (area, production, kg_ha)):
                raise ValueError
        except ValueError:
            counts["missing_or_invalid"] += 1
            continue
        # Allow only rounding to the displayed hectare, tonne and kg/ha.
        if abs(production * 1000 / area - kg_ha) > 0.15 * kg_ha or production / area > 150:
            counts["inconsistent_yield"] += 1
            continue
        if abs(production * 1000 - kg_ha * area) > 500 + (area + kg_ha) / 2 + 0.25:
            counts["inconsistent_yield"] += 1
            continue
        records.append(dict(
            state="Kerala", district=district, agricultural_year=year,
            crop_name="Papaya" if crop == "Pappaya" else crop,
            season="ANNUAL", cultivated_area_ha=area, production_tonnes=production,
            reported_yield_t_ha=kg_ha / 1000, official_source=f"Kerala DES EARAS {CATALOG}",
            source_record_id=f"{digest[:16]}:{district}:{crop}:{year}",
            # Availability of this edition, never backdated to the harvest year.
            publication_date=version.isoformat(),
        ))
    print(dict(rows=len(rows), accepted=len(records), version=str(version), sha256=digest, **counts))
    return records


def fetch_records():
    with httpx.Client(timeout=45) as client:
        page = client.get(CATALOG).raise_for_status().text
        meta = json.loads(html.unescape(re.search(r'data-page="([^"]+)"', page)[1]))["props"]
        detail = meta["detail"]
        version = date.fromisoformat(detail["updated_at"][:10])
        if detail["id"] != 28 or "EARAS" not in detail["name"] or version > date.today():
            raise ValueError("Unexpected Kerala DES edition")
        records = prepare(client.get(EXPORT).raise_for_status().content, version)
    if not records:
        raise ValueError("No usable EARAS records")
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    records = fetch_records()
    if args.apply:
        with SessionLocal() as db:
            run = production_ingestor.ingest_records(db, records, job_name="kerala_des_earas")
            print(run.status, run.records_inserted, run.records_skipped_duplicate)
            if run.status != "SUCCESS":
                raise RuntimeError("Check the ingestion report")


if __name__ == "__main__":
    main()
