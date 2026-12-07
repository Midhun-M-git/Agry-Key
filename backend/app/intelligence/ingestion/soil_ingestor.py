"""Soil Intelligence Adapter & Priority Resolver (SHC -> District Survey -> SoilGrids v2.0)."""

from datetime import datetime, timezone
import logging
import math
from typing import Any, Dict, Optional

try:
    import httpx
except ImportError:
    httpx = None

from sqlalchemy.orm import Session

from app.core.regions import district_registry
from app.intelligence.constants import DataQuality, ValidationStatus
from app.intelligence.ingestion.base_ingestor import (
    BaseSourceAdapter,
    SourceAdapterMetadata,
    build_stable_dedupe_key,
    retry_with_backoff,
)
from app.intelligence.processing.normalizer import normalize_district_name, normalize_state_name
from app.models.soil import DistrictSoilSurvey, FarmerSoilHealthCard, SoilSpatialEstimate
from app.services.agricultural_data_service import agricultural_data_service

logger = logging.getLogger(__name__)

SOILGRIDS_URL = "https://rest.isric.org/soilgrids/v2.0/properties/query"


def is_valid_coordinates(latitude: Optional[float], longitude: Optional[float]) -> bool:
    """Validate geographic bounds and reject (0, 0) fallback coordinates."""
    if latitude is None or longitude is None:
        return False
    try:
        lat = float(latitude)
        lon = float(longitude)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return False
    if abs(lat) < 1e-6 and abs(lon) < 1e-6:
        return False
    return (-90.0 <= lat <= 90.0) and (-180.0 <= lon <= 180.0)


def _infer_texture(clay_pct: Optional[float], sand_pct: Optional[float]) -> Optional[str]:
    if clay_pct is None or sand_pct is None:
        return None
    if clay_pct >= 40.0:
        return "CLAY"
    if sand_pct >= 70.0:
        return "SANDY_LOAM"
    if clay_pct >= 20.0 and sand_pct >= 45.0:
        return "SANDY_CLAY_LOAM"
    return "LOAMY"


class SoilGridsAdapter(BaseSourceAdapter):
    """ISRIC SoilGrids v2.0 250m spatial soil property adapter (estimated spatial fallback only)."""

    def __init__(self, timeout_seconds: float = 15.0):
        self.timeout_seconds = timeout_seconds

    def get_metadata(self) -> SourceAdapterMetadata:
        return SourceAdapterMetadata(
            source_id="soilgrids_v2",
            dataset_id="isric_soilgrids_v2_0-5cm",
            geographic_coverage="Global 250m grid",
            supported_date_range="Static spatial prediction (250m)",
            unit_metadata={
                "phh2o": "pH * 10 -> pH",
                "soc": "dg/kg -> % (divide by 100)",
                "nitrogen": "cg/kg (total nitrogen, preserved in provider unit)",
                "clay": "g/kg -> % (divide by 10)",
                "sand": "g/kg -> % (divide by 10)",
            },
            provenance="ISRIC SoilGrids v2.0 (CC BY 4.0) — Spatial Estimate",
            availability_status="AVAILABLE",
        )

    def fetch_point(self, latitude: float, longitude: float, depth: str = "0-5cm") -> Optional[Dict[str, Any]]:
        if httpx is None:
            return None
        params = {
            "lon": round(float(longitude), 4),
            "lat": round(float(latitude), 4),
            "property": ["phh2o", "soc", "nitrogen", "clay", "sand"],
            "depth": depth,
            "value": "mean",
        }

        def _do_get() -> Dict[str, Any]:
            with httpx.Client(timeout=self.timeout_seconds, headers={"User-Agent": "AgryKey-Agriculture/1.0"}) as client:
                resp = client.get(SOILGRIDS_URL, params=params)
                resp.raise_for_status()
                return resp.json()

        return retry_with_backoff(_do_get, max_retries=3)

    def parse_record(self, raw: Dict[str, Any], fetched_at: datetime) -> Dict[str, Any]:
        layers = raw.get("properties", {}).get("layers", []) or []
        vals: Dict[str, Optional[float]] = {}
        for layer in layers:
            name = layer.get("name")
            depths = layer.get("depths", []) or []
            if name and depths:
                mean_v = depths[0].get("values", {}).get("mean")
                if mean_v is not None:
                    vals[name] = float(mean_v)

        ph = round(vals["phh2o"] / 10.0, 2) if "phh2o" in vals else None
        oc_pct = round(vals["soc"] / 100.0, 3) if "soc" in vals else None
        # Preserve SoilGrids Total Nitrogen in provider unit (cg/kg); never convert to plant-available kg/ha
        total_n_cg_kg = round(vals["nitrogen"], 2) if "nitrogen" in vals else None
        clay_pct = round(vals["clay"] / 10.0, 1) if "clay" in vals else None
        sand_pct = round(vals["sand"] / 10.0, 1) if "sand" in vals else None
        return {
            "ph_level": ph,
            "organic_carbon_percent": oc_pct,
            "total_nitrogen_cg_per_kg": total_n_cg_kg,
            "total_nitrogen_unit": "cg/kg" if total_n_cg_kg is not None else None,
            "clay_percent": clay_pct,
            "sand_percent": sand_pct,
            "soil_texture": _infer_texture(clay_pct, sand_pct),
            "fetched_at": fetched_at,
        }


class SoilIngestor:
    """Resolves soil properties with strict priority & provenance, caching SoilGrids spatial lookups."""

    def __init__(self, adapter: Optional[SoilGridsAdapter] = None):
        self.adapter = adapter or SoilGridsAdapter()

    def get_or_fetch_soilgrids(
        self,
        db: Session,
        *,
        latitude: float,
        longitude: float,
        state: Optional[str] = None,
        district: Optional[str] = None,
        depth_cm: str = "0-5cm",
        allow_remote: bool = True,
    ) -> Optional[SoilSpatialEstimate]:
        if not is_valid_coordinates(latitude, longitude):
            return None
        lat_r = round(float(latitude), 3)
        lon_r = round(float(longitude), 3)
        dedupe_key = build_stable_dedupe_key("soilgrids_v2", lat_r, lon_r, depth_cm)

        cached = (
            db.query(SoilSpatialEstimate)
            .filter(SoilSpatialEstimate.dedupe_key == dedupe_key)
            .first()
        )
        if cached is not None:
            return cached
        if not allow_remote:
            return None

        try:
            raw = self.adapter.fetch_point(latitude=lat_r, longitude=lon_r, depth=depth_cm)
            if not raw:
                return None
            parsed = self.adapter.parse_record(raw, datetime.now(timezone.utc))
            if parsed["ph_level"] is None and parsed["organic_carbon_percent"] is None:
                return None
            row = SoilSpatialEstimate(
                state=normalize_state_name(state) if state else None,
                district=normalize_district_name(district) if district else None,
                latitude=lat_r,
                longitude=lon_r,
                depth_cm=depth_cm,
                ph_level=parsed["ph_level"],
                organic_carbon_percent=parsed["organic_carbon_percent"],
                nitrogen_kg_per_hectare=None,
                total_nitrogen_cg_per_kg=parsed["total_nitrogen_cg_per_kg"],
                total_nitrogen_unit=parsed["total_nitrogen_unit"],
                clay_percent=parsed["clay_percent"],
                sand_percent=parsed["sand_percent"],
                soil_texture=parsed["soil_texture"],
                official_source="SoilGrids v2.0",
                spatial_resolution="250m",
                data_quality=DataQuality.ESTIMATED.value,
                validation_status=ValidationStatus.VALID.value,
                dedupe_key=dedupe_key,
                fetched_at=parsed["fetched_at"],
            )
            db.add(row)
            db.commit()
            db.refresh(row)
            return row
        except Exception as exc:
            db.rollback()
            logger.warning(f"[SoilIngestor] SoilGrids lookup failed for ({lat_r}, {lon_r}): {exc}")
            return None

    def resolve_soil_with_provenance(
        self,
        db: Session,
        *,
        farmer_profile_id: Optional[int] = None,
        plot_id: Optional[int] = None,
        state: Optional[str] = None,
        district: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        allow_remote_soilgrids: bool = False,
    ) -> Dict[str, Any]:
        """
        Priority:
        1. FarmerSoilHealthCard (FARMER_PROVIDED laboratory observation)
        2. DistrictSoilSurvey DB / bundled soil_survey.json (ESTIMATED ground survey)
        3. SoilSpatialEstimate / SoilGrids v2.0 (ESTIMATED 250m spatial fallback, when coords exist)
        4. UNAVAILABLE / INSUFFICIENT_DATA
        """
        if farmer_profile_id is not None:
            q = db.query(FarmerSoilHealthCard).filter(
                FarmerSoilHealthCard.farmer_profile_id == farmer_profile_id
            )
            if plot_id is not None:
                plot_shc = q.filter(FarmerSoilHealthCard.plot_id == plot_id).order_by(
                    FarmerSoilHealthCard.issue_date.desc(), FarmerSoilHealthCard.id.desc()
                ).first()
            else:
                plot_shc = None
            shc = plot_shc or q.order_by(FarmerSoilHealthCard.issue_date.desc(), FarmerSoilHealthCard.id.desc()).first()
            if shc is not None:
                return {
                    "status": "AVAILABLE",
                    "source_classification": "FARMER_LABORATORY",
                    "measurement_type": "FARMER_LABORATORY",
                    "data_quality": DataQuality.FARMER_PROVIDED.value,
                    "source": shc.testing_lab_name or "Farmer Soil Health Card",
                    "spatial_resolution": "FARM_PLOT",
                    "observation_date": shc.issue_date.date().isoformat() if shc.issue_date else None,
                    "ph_level": shc.ph_level,
                    "organic_carbon_percent": shc.organic_carbon_percent,
                    "nitrogen_status": shc.nitrogen_status,
                    "phosphorus_status": shc.phosphorus_status,
                    "potassium_status": shc.potassium_status,
                    "soil_texture": None,
                }

        norm_dist = normalize_district_name(district) if district else ""
        if norm_dist:
            survey = (
                db.query(DistrictSoilSurvey)
                .filter(DistrictSoilSurvey.district.ilike(norm_dist))
                .order_by(DistrictSoilSurvey.tested_at.desc())
                .first()
            )
            if survey is not None:
                return {
                    "status": "AVAILABLE",
                    "source_classification": "DISTRICT_SURVEY_ESTIMATE",
                    "measurement_type": "DISTRICT_SURVEY_ESTIMATE",
                    "data_quality": DataQuality.ESTIMATED.value,
                    "source": survey.surveyor_name or "District Soil Survey",
                    "spatial_resolution": "TALUQ_BLOCK",
                    "observation_date": survey.tested_at.date().isoformat() if survey.tested_at else None,
                    "ph_level": survey.ph_level,
                    "organic_carbon_percent": survey.organic_carbon_percent,
                    "nitrogen_kg_per_hectare": survey.nitrogen_kg_per_hectare,
                    "phosphorus_kg_per_hectare": survey.phosphorus_kg_per_hectare,
                    "potassium_kg_per_hectare": survey.potassium_kg_per_hectare,
                    "electrical_conductivity_ec": survey.electrical_conductivity_ec,
                    "soil_texture": survey.soil_type,
                }

            # Fallback to bundled regional soil_survey.json via district_registry
            reg_survey = district_registry.get_soil_survey(norm_dist)
            if reg_survey and reg_survey.get("panchayaths_and_taluks"):
                picked = reg_survey["panchayaths_and_taluks"][0]
                return {
                    "status": "AVAILABLE",
                    "source_classification": "DISTRICT_SURVEY_ESTIMATE",
                    "measurement_type": "DISTRICT_SURVEY_ESTIMATE",
                    "data_quality": DataQuality.ESTIMATED.value,
                    "source": f"Regional Soil Survey Registry ({picked.get('taluk', norm_dist)})",
                    "spatial_resolution": "DISTRICT_TALUQ",
                    "observation_date": reg_survey.get("last_updated"),
                    "ph_level": picked.get("ph_level"),
                    "organic_carbon_percent": picked.get("organic_carbon_percent"),
                    "nitrogen_kg_per_hectare": picked.get("nitrogen_kg_ha"),
                    "phosphorus_kg_per_hectare": picked.get("phosphorus_kg_ha"),
                    "potassium_kg_per_hectare": picked.get("potassium_kg_ha"),
                    "soil_texture": picked.get("predominant_soil_type"),
                }

        if is_valid_coordinates(latitude, longitude):
            sg = self.get_or_fetch_soilgrids(
                db,
                latitude=latitude,  # type: ignore[arg-type]
                longitude=longitude,  # type: ignore[arg-type]
                state=state,
                district=district,
                allow_remote=allow_remote_soilgrids,
            )
            if sg is not None:
                return {
                    "status": "AVAILABLE",
                    "source_classification": "SOILGRIDS_SPATIAL_ESTIMATE",
                    "measurement_type": "SOILGRIDS_SPATIAL_ESTIMATE",
                    "data_quality": DataQuality.ESTIMATED.value,
                    "source": sg.official_source,
                    "depth_cm": sg.depth_cm,
                    "spatial_resolution": sg.spatial_resolution,
                    "observation_date": None,
                    "retrieved_at": sg.fetched_at.isoformat() if sg.fetched_at else None,
                    "ph_level": sg.ph_level,
                    "organic_carbon_percent": sg.organic_carbon_percent,
                    "total_nitrogen_cg_per_kg": sg.total_nitrogen_cg_per_kg,
                    "total_nitrogen_unit": sg.total_nitrogen_unit,
                    "nitrogen_kg_per_hectare": None,
                    "clay_percent": sg.clay_percent,
                    "sand_percent": sg.sand_percent,
                    "soil_texture": sg.soil_texture,
                }

        return {
            "status": "INSUFFICIENT_DATA",
            "measurement_type": "UNAVAILABLE",
            "data_quality": DataQuality.UNAVAILABLE.value,
            "source": None,
            "spatial_resolution": None,
            "ph_level": None,
            "organic_carbon_percent": None,
        }


soil_ingestor = SoilIngestor()
