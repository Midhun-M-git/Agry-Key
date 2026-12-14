"""Fuel Price Ingestion (PPAC) and Transparent Transport Cost Calculation."""

import csv
from datetime import datetime, timezone
import logging
import math
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.intelligence.constants import DataQuality
from app.intelligence.processing.evidence import today_ist
from app.intelligence.ingestion.base_ingestor import (
    BaseSourceAdapter,
    SourceAdapterMetadata,
    build_stable_dedupe_key,
    record_ingestion_summary,
)
from app.intelligence.processing.normalizer import (
    normalize_district_name,
    normalize_state_name,
    parse_observation_date,
)
from app.models.economics import FuelPriceIndex, TransportCostIndex

logger = logging.getLogger(__name__)


def calculate_transport_cost(
    *,
    one_way_distance_km: Optional[float] = None,
    distance_km: Optional[float] = None,
    diesel_price_inr_per_litre: Optional[float] = None,
    diesel_rate_per_liter: Optional[float] = None,
    quantity_tonnes: Optional[float] = None,
    predicted_yield_t_per_ha: Optional[float] = None,
    cultivated_area_ha: Optional[float] = None,
    vehicle_efficiency_km_per_litre: Optional[float] = None,
    vehicle_capacity_tonnes: Optional[float] = None,
    tolls_inr: float = 0.0,
    driver_charges_inr: float = 0.0,
    loading_unloading_inr: float = 0.0,
    other_transport_expenses_inr: float = 0.0,
) -> Dict[str, Any]:
    """
    Authoritative, transparent fuel-indexed transport cost model (no fabricated defaults):
      round_trip_km          = one_way_distance_km * 2
      fuel_litres            = round_trip_km / vehicle_efficiency_km_per_litre
      fuel_cost_inr          = fuel_litres * diesel_price_inr_per_litre
      cost_per_trip          = fuel_cost_inr + tolls + driver_charges + loading_unloading + other
      number_of_trips        = ceil(quantity_tonnes / vehicle_capacity_tonnes)
      total_transport_cost   = number_of_trips * cost_per_trip
      transport_cost_per_t   = total_transport_cost / quantity_tonnes
      transport_cost_per_ha  = total_transport_cost / cultivated_area_ha
    """
    eff_dist = one_way_distance_km if one_way_distance_km is not None else distance_km
    eff_diesel = diesel_price_inr_per_litre if diesel_price_inr_per_litre is not None else diesel_rate_per_liter

    eff_qty_t = quantity_tonnes
    if eff_qty_t is None and predicted_yield_t_per_ha is not None and cultivated_area_ha is not None:
        eff_qty_t = float(predicted_yield_t_per_ha) * float(cultivated_area_ha)

    if eff_qty_t is not None and math.isfinite(eff_qty_t) and eff_qty_t == 0.0:
        return {
            "status": "ZERO_PRODUCTION",
            "missing_inputs": [],
            "quantity_tonnes": 0.0,
            "number_of_trips": 0,
            "fractional_expected_trips": 0.0,
            "cost_per_trip_inr": None,
            "total_transport_cost_inr": 0.0,
            "transport_cost_per_tonne_inr": None,
            "transport_cost_per_quintal_inr": None,
            "transport_cost_per_ha_inr": 0.0 if (cultivated_area_ha and cultivated_area_ha > 0) else None,
        }

    missing: List[str] = []
    if eff_dist is None or not math.isfinite(eff_dist) or eff_dist <= 0:
        missing.append("one_way_distance_km")
    if eff_diesel is None or not math.isfinite(eff_diesel) or eff_diesel <= 0:
        missing.append("diesel_price_inr_per_litre")
    if eff_qty_t is None or not math.isfinite(eff_qty_t) or eff_qty_t <= 0:
        missing.append("quantity_tonnes")
    if vehicle_efficiency_km_per_litre is None or not math.isfinite(vehicle_efficiency_km_per_litre) or vehicle_efficiency_km_per_litre <= 0:
        missing.append("vehicle_efficiency_km_per_litre")
    if vehicle_capacity_tonnes is None or not math.isfinite(vehicle_capacity_tonnes) or vehicle_capacity_tonnes <= 0:
        missing.append("vehicle_capacity_tonnes")

    if missing:
        return {
            "status": "UNAVAILABLE",
            "missing_inputs": missing,
            "quantity_tonnes": eff_qty_t,
            "diesel_price_inr_per_litre": eff_diesel,
            "number_of_trips": None,
            "fractional_expected_trips": None,
            "fuel_litres_per_trip": None,
            "fuel_cost_per_trip_inr": None,
            "cost_per_trip_inr": None,
            "total_transport_cost_inr": None,
            "transport_cost_per_tonne_inr": None,
            "transport_cost_per_quintal_inr": None,
            "transport_cost_per_ha_inr": None,
        }

    round_trip_km = float(eff_dist) * 2.0
    fuel_litres = round_trip_km / float(vehicle_efficiency_km_per_litre)
    fuel_cost_inr = fuel_litres * float(eff_diesel)
    other_trip_costs = (
        float(tolls_inr)
        + float(driver_charges_inr)
        + float(loading_unloading_inr)
        + float(other_transport_expenses_inr)
    )
    cost_per_trip = fuel_cost_inr + other_trip_costs

    fractional_trips = float(eff_qty_t) / float(vehicle_capacity_tonnes)
    num_trips = int(math.ceil(fractional_trips))
    total_transport_cost = num_trips * cost_per_trip
    per_tonne = total_transport_cost / float(eff_qty_t)
    per_quintal = total_transport_cost / (float(eff_qty_t) * 10.0)
    per_ha = (
        total_transport_cost / float(cultivated_area_ha)
        if cultivated_area_ha is not None and math.isfinite(cultivated_area_ha) and cultivated_area_ha > 0
        else None
    )

    return {
        "status": "ESTIMATED",
        "missing_inputs": [],
        "one_way_distance_km": round(float(eff_dist), 2),
        "round_trip_km": round(round_trip_km, 2),
        "vehicle_efficiency_km_per_litre": float(vehicle_efficiency_km_per_litre),
        "vehicle_capacity_tonnes": float(vehicle_capacity_tonnes),
        "diesel_price_inr_per_litre": round(float(eff_diesel), 2),
        "quantity_tonnes": round(float(eff_qty_t), 4),
        "fuel_litres_per_trip": round(fuel_litres, 3),
        "fuel_cost_per_trip_inr": round(fuel_cost_inr, 2),
        "other_trip_costs_inr": round(other_trip_costs, 2),
        "cost_per_trip_inr": round(cost_per_trip, 2),
        "fractional_expected_trips": round(fractional_trips, 4),
        "number_of_trips": num_trips,
        "total_transport_cost_inr": round(total_transport_cost, 2),
        "transport_cost_per_tonne_inr": round(per_tonne, 2),
        "transport_cost_per_quintal_inr": round(per_quintal, 2),
        "transport_cost_per_ha_inr": round(per_ha, 2) if per_ha is not None else None,
    }


class FuelPriceCsvAdapter(BaseSourceAdapter):
    """Parses official PPAC / state-level diesel & petrol retail prices."""

    def get_metadata(self) -> SourceAdapterMetadata:
        return SourceAdapterMetadata(
            source_id="ppac_fuel_csv",
            dataset_id="fuel_price_index",
            geographic_coverage="State / District",
            supported_date_range="Daily / Periodic",
            unit_metadata={"diesel": "INR/liter", "petrol": "INR/liter"},
            provenance="PPAC Portal (Ministry of Petroleum & Natural Gas)",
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
        return {
            "state": normalize_state_name(raw.get("state") or "Kerala"),
            "district": normalize_district_name(raw.get("district") or raw.get("city") or ""),
            "diesel_rate_per_liter": self._to_float(raw.get("diesel_rate_per_liter") or raw.get("diesel")),
            "petrol_rate_per_liter": self._to_float(raw.get("petrol_rate_per_liter") or raw.get("petrol")),
            "effective_date": parse_observation_date(raw.get("effective_date") or raw.get("date")),
            "official_source": str(raw.get("official_source") or raw.get("source") or "PPAC Portal").strip(),
            "source_record_id": str(raw.get("source_record_id")).strip() if raw.get("source_record_id") else None,
            "fetched_at": fetched_at,
        }


class FuelIngestor:
    """Ingests PPAC/official fuel prices and resolves latest district/state diesel rates."""

    def __init__(self, adapter: Optional[FuelPriceCsvAdapter] = None):
        self.adapter = adapter or FuelPriceCsvAdapter()

    def ingest_records(
        self,
        db: Session,
        records: List[Dict[str, Any]],
        job_name: str = "fuel_price_ingestion",
    ) -> Any:
        started_at = datetime.now(timezone.utc)
        inserted = skipped_dup = rejected = 0
        seen_keys = set()
        eff_dates = []

        # Normalize + dedupe-key all records first so existing keys can be
        # bulk-fetched in one query instead of one SELECT per record.
        normalized = []
        pending_keys = []
        for raw in records:
            norm = self.adapter.parse_record(raw, started_at)
            diesel = norm["diesel_rate_per_liter"]
            petrol = norm["petrol_rate_per_liter"]
            if (
                not norm["state"]
                or not norm["district"]
                or diesel is None
                or petrol is None
                or diesel <= 0
                or petrol <= 0
            ):
                rejected += 1
                continue
            dedupe_key = build_stable_dedupe_key(
                norm["state"],
                norm["district"],
                norm["effective_date"].isoformat() if norm["effective_date"] else "undated",
                norm["official_source"],
            )
            if dedupe_key in seen_keys:
                skipped_dup += 1
                continue
            seen_keys.add(dedupe_key)
            normalized.append((norm, dedupe_key))
            pending_keys.append(dedupe_key)

        existing_keys = set()
        if pending_keys:
            for (key,) in (
                db.query(FuelPriceIndex.dedupe_key)
                .filter(FuelPriceIndex.dedupe_key.in_(pending_keys))
                .all()
            ):
                existing_keys.add(key)

        for norm, dedupe_key in normalized:
            if dedupe_key in existing_keys:
                skipped_dup += 1
                continue
            db.add(
                FuelPriceIndex(
                    state=norm["state"],
                    district=norm["district"],
                    diesel_rate_per_liter=norm["diesel_rate_per_liter"],
                    petrol_rate_per_liter=norm["petrol_rate_per_liter"],
                    effective_date=norm["effective_date"],
                    official_source=norm["official_source"],
                    source_record_id=norm["source_record_id"],
                    data_quality=DataQuality.HISTORICAL.value,
                    dedupe_key=dedupe_key,
                    updated_at=started_at,
                )
            )
            seen_keys.add(dedupe_key)
            inserted += 1
            if norm["effective_date"]:
                eff_dates.append(norm["effective_date"])

        db.flush()
        total = db.query(FuelPriceIndex).count()
        return record_ingestion_summary(
            db,
            job_name=job_name,
            dataset_type="fuel_prices",
            resource_id="ppac_fuel_csv",
            started_at=started_at,
            fetched=len(records),
            inserted=inserted,
            skipped_dup=skipped_dup,
            flagged=0,
            rejected=rejected,
            total_table_records=total,
            valid_table_records=total,
            flagged_table_records=0,
            earliest_date=min(eff_dates) if eff_dates else None,
            latest_date=max(eff_dates) if eff_dates else None,
        )

    def ingest_from_csv(self, db: Session, csv_path: str) -> Any:
        with open(csv_path, "r", encoding="utf-8-sig") as fp:
            rows = list(csv.DictReader(fp))
        return self.ingest_records(db, rows, job_name="fuel_csv_ingestion")

    @staticmethod
    def get_latest_diesel_rate(db: Session, state: str, district: Optional[str] = None) -> Optional[FuelPriceIndex]:
        norm_state = normalize_state_name(state)
        norm_dist = normalize_district_name(district) if district else ""
        if norm_dist:
            row = (
                db.query(FuelPriceIndex)
                .filter(
                    FuelPriceIndex.effective_date <= today_ist(),
                    FuelPriceIndex.district.ilike(norm_dist),
                    FuelPriceIndex.state.ilike(norm_state),
                )
                .order_by(FuelPriceIndex.effective_date.desc(), FuelPriceIndex.updated_at.desc())
                .first()
            )
            # A different district cannot supply a local freight rate.
            return row
        return (
            db.query(FuelPriceIndex)
            .filter(FuelPriceIndex.state.ilike(norm_state), FuelPriceIndex.effective_date <= today_ist())
            .order_by(FuelPriceIndex.effective_date.desc(), FuelPriceIndex.updated_at.desc())
            .first()
        )


fuel_ingestor = FuelIngestor()
