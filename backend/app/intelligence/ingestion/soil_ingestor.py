"""Soil Intelligence Adapter & Priority Resolver (SHC -> District Survey -> SoilGrids v2.0)."""

from datetime import datetime, timezone
import logging
import math
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

try:
    import httpx
except ImportError:
    httpx = None

from sqlalchemy.orm import Session

from app.core.regions import district_registry
from app.intelligence.constants import DISTRICT_CENTROIDS, DataQuality, ValidationStatus
from app.intelligence.ingestion.base_ingestor import (
    BaseSourceAdapter,
    SourceAdapterMetadata,
    build_stable_dedupe_key,
    retry_with_backoff,
)
from app.intelligence.processing.normalizer import normalize_district_name, normalize_state_name
from app.models.farm import AgriculturalPlot
from app.models.soil import DistrictSoilSurvey, FarmerSoilHealthCard, SoilSpatialEstimate
from app.services.geographic_master_service import geographic_master_service, normalize_geo_name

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


def _strip_admin_suffixes(value: Optional[str]) -> str:
    """Normalize local body names while stripping administrative unit suffixes."""
    norm = normalize_geo_name(value)
    if not norm:
        return ""
    stripped = re.sub(
        r"\b(grama\s+panchayath?|block\s+panchayath?|panchayath?|municipality|corporation|taluk|block|village)\b",
        " ",
        norm,
    )
    return " ".join(stripped.split())


def _expand_locality_terms(values: Iterable[Optional[str]]) -> Set[str]:
    terms: Set[str] = set()
    for val in values:
        if not val:
            continue
        for part in re.split(r"[/,|;]+", str(val)):
            norm = normalize_geo_name(part)
            stripped = _strip_admin_suffixes(part)
            if norm:
                terms.add(norm)
            if stripped:
                terms.add(stripped)
    return terms


def _verified_geo_locality_terms(db: Optional[Session]) -> Set[str]:
    """Locality name/alias terms backed exclusively by records explicitly marked VERIFIED.

    Missing or non-VERIFIED ``verification_status`` values are never treated as
    verified; only ``VERIFIED`` records contribute official names and aliases.
    """
    terms: Set[str] = set()
    for node_raw in geographic_master_service._load_nodes(db):
        status = geographic_master_service._get_field(node_raw, "verification_status")
        if str(status or "").strip().upper() != "VERIFIED":
            continue
        official = geographic_master_service._get_field(node_raw, "official_name")
        aliases = geographic_master_service._get_field(node_raw, "aliases") or []
        terms.update(_expand_locality_terms([official, *aliases]))
    return terms


def _trusted_entry_aliases(entry: Dict[str, Any], verified_terms: Set[str]) -> List[str]:
    """Keep only survey-entry aliases corroborated by verified geographic master data."""
    trusted: List[str] = []
    for alias in entry.get("aliases") or []:
        if _expand_locality_terms([alias]) & verified_terms:
            trusted.append(alias)
    return trusted


def _is_district_centroid_coordinate(
    latitude: Optional[float],
    longitude: Optional[float],
    district: Optional[str] = None,
    coordinate_source: Optional[str] = None,
) -> bool:
    if coordinate_source and str(coordinate_source).strip().upper() == "DISTRICT_CENTROID":
        return True
    if not is_valid_coordinates(latitude, longitude):
        return False
    lat_r = round(float(latitude), 3)
    lon_r = round(float(longitude), 3)
    norm_dist = normalize_district_name(district) if district else ""
    candidates = (
        [DISTRICT_CENTROIDS[norm_dist]]
        if norm_dist and norm_dist in DISTRICT_CENTROIDS
        else list(DISTRICT_CENTROIDS.values())
    )
    for _st, c_lat, c_lon in candidates:
        if abs(lat_r - round(c_lat, 3)) <= 1e-3 and abs(lon_r - round(c_lon, 3)) <= 1e-3:
            return True
    return False


def _is_placeholder_registry_entry(reg_survey: Dict[str, Any], entry: Dict[str, Any]) -> bool:
    """Reject template skeleton survey rows lacking measured parameters & survey authority."""
    has_authority = bool(reg_survey.get("survey_authority"))
    has_updated = bool(reg_survey.get("last_updated"))
    panchayat = str(entry.get("village_panchayath") or "").strip().lower()
    has_direct_ph = entry.get("ph_level") is not None
    if not has_direct_ph:
        return True
    if not has_authority and not has_updated and panchayat == "primary agricultural block":
        return True
    return False


class SoilIngestor:
    """Resolves soil properties with strict priority & provenance, caching SoilGrids spatial lookups."""

    def __init__(self, adapter: Optional[SoilGridsAdapter] = None):
        self.adapter = adapter or SoilGridsAdapter()

    def get_or_fetch_soilgrids(
        self,
        db: Optional[Session],
        *,
        latitude: float,
        longitude: float,
        state: Optional[str] = None,
        district: Optional[str] = None,
        depth_cm: str = "0-5cm",
        allow_remote: bool = True,
    ) -> Optional[SoilSpatialEstimate]:
        if db is None or not is_valid_coordinates(latitude, longitude):
            return None
        lat_r = round(float(latitude), 3)
        lon_r = round(float(longitude), 3)
        dedupe_key = build_stable_dedupe_key("soilgrids_v2", lat_r, lon_r, depth_cm)

        cached = (
            db.query(SoilSpatialEstimate)
            .filter(SoilSpatialEstimate.dedupe_key == dedupe_key)
            .filter(SoilSpatialEstimate.validation_status == ValidationStatus.VALID.value)
            .first()
        )
        if cached is not None:
            return cached
        # An invalid cached row (REJECTED/FLAGGED/etc.) is refreshed in place
        # below rather than duplicated under the same unique dedupe_key.
        existing = (
            db.query(SoilSpatialEstimate)
            .filter(SoilSpatialEstimate.dedupe_key == dedupe_key)
            .first()
        )
        if existing is not None and existing.validation_status == ValidationStatus.VALID.value:
            return existing
        if not allow_remote:
            return None

        # Fetch/parse outside any write transaction so a remote failure never
        # disturbs the caller's pending changes.
        try:
            raw = self.adapter.fetch_point(latitude=lat_r, longitude=lon_r, depth=depth_cm)
            if not raw:
                return None
            parsed = self.adapter.parse_record(raw, datetime.now(timezone.utc))
            if parsed["ph_level"] is None and parsed["organic_carbon_percent"] is None:
                return None
        except Exception as exc:
            logger.warning(f"[SoilIngestor] SoilGrids lookup failed for ({lat_r}, {lon_r}): {exc}")
            return None

        fields = dict(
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
        try:
            # SAVEPOINT-scoped flush (never committed): the cache write stays
            # inside the caller's transaction, so a successful refresh does not
            # commit unrelated pending changes and a failure rolls back only
            # this write — never the caller's. Invalid rows refresh in place
            # instead of duplicating the unique dedupe_key.
            with db.begin_nested():
                if existing is not None:
                    for key, value in fields.items():
                        setattr(existing, key, value)
                    row = existing
                else:
                    row = SoilSpatialEstimate(**fields)
                    db.add(row)
                db.flush()
                db.refresh(row)
            return row
        except Exception as exc:
            logger.warning(f"[SoilIngestor] SoilGrids cache write failed for ({lat_r}, {lon_r}): {exc}")
            return None

    def _resolve_local_survey_match(
        self,
        db: Optional[Session],
        *,
        state: Optional[str],
        norm_dist: str,
        locality_terms: Set[str],
        block_taluk_terms: Set[str],
        geo_id: Optional[str],
        requested_locality: Optional[str],
        retrieved_at: str,
    ) -> Optional[Dict[str, Any]]:
        """Resolve an official local soil survey matching exact locality or block/taluk without cross-village fallback."""
        if not norm_dist or (not locality_terms and not block_taluk_terms and not geo_id):
            return None

        # 1. Database ground surveys (DistrictSoilSurvey)
        if db is not None:
            q = db.query(DistrictSoilSurvey).filter(DistrictSoilSurvey.district.ilike(norm_dist))
            if state:
                q = q.filter(DistrictSoilSurvey.state.ilike(state))
            rows = q.order_by(DistrictSoilSurvey.tested_at.desc(), DistrictSoilSurvey.id.desc()).all()

            # Pass 1: exact village/panchayat match
            if locality_terms:
                for row in rows:
                    row_vill_terms = _expand_locality_terms([row.village_panchayath])
                    if row_vill_terms and (locality_terms & row_vill_terms):
                        return self._format_db_survey_result(
                            row,
                            scope="GRAMA_PANCHAYAT_OR_VILLAGE",
                            spatial_resolution="VILLAGE_PANCHAYAT",
                            is_exact_match=True,
                            requested_locality=requested_locality,
                            geo_id=geo_id,
                            retrieved_at=retrieved_at,
                        )
            else:
                # Pass 2: block/taluk match ONLY when no specific village was requested (or row is explicitly block/taluk-scoped)
                if block_taluk_terms:
                    for row in rows:
                        row_taluk_terms = _expand_locality_terms([row.taluk_block])
                        if row_taluk_terms and (block_taluk_terms & row_taluk_terms):
                            return self._format_db_survey_result(
                                row,
                                scope="BLOCK_TALUK",
                                spatial_resolution="BLOCK_TALUK",
                                is_exact_match=False,
                                requested_locality=requested_locality,
                                geo_id=geo_id,
                                retrieved_at=retrieved_at,
                            )

            # Also allow an explicitly block-wide DB row (village_panchayath is empty) to match block_taluk_terms
            if locality_terms and block_taluk_terms:
                for row in rows:
                    if row.village_panchayath and str(row.village_panchayath).strip():
                        continue
                    row_taluk_terms = _expand_locality_terms([row.taluk_block])
                    if row_taluk_terms and (block_taluk_terms & row_taluk_terms):
                        return self._format_db_survey_result(
                            row,
                            scope="BLOCK_TALUK",
                            spatial_resolution="BLOCK_TALUK",
                            is_exact_match=False,
                            requested_locality=requested_locality,
                            geo_id=geo_id,
                            retrieved_at=retrieved_at,
                        )

        # 2. Bundled official regional survey registry (soil_survey.json)
        reg_survey = district_registry.get_soil_survey(norm_dist)
        if not reg_survey:
            return None
        if state and reg_survey.get("state"):
            if normalize_state_name(str(reg_survey["state"])) != normalize_state_name(state):
                return None

        entries = reg_survey.get("panchayaths_and_taluks") or []
        valid_entries = [e for e in entries if not _is_placeholder_registry_entry(reg_survey, e)]
        verified_terms = _verified_geo_locality_terms(db)

        # Pass 1: exact village/panchayat match. A supplied geo_id may corroborate
        # an entry but never independently authorizes an exact match: the locality
        # terms must match, and a conflicting entry geo_id disqualifies the entry.
        if geo_id or locality_terms:
            for entry in valid_entries:
                entry_geo_id = entry.get("geo_id")
                entry_vill_terms = _expand_locality_terms(
                    [
                        entry.get("village_panchayath"),
                        *_trusted_entry_aliases(entry, verified_terms),
                    ]
                )
                vill_hit = bool(locality_terms and entry_vill_terms and (locality_terms & entry_vill_terms))
                if not vill_hit:
                    continue
                if geo_id and entry_geo_id and str(entry_geo_id) != str(geo_id):
                    continue
                return self._format_registry_survey_result(
                        reg_survey,
                        entry,
                        norm_dist=norm_dist,
                        scope="GRAMA_PANCHAYAT_OR_VILLAGE",
                        spatial_resolution="VILLAGE_PANCHAYAT",
                        is_exact_match=True,
                        requested_locality=requested_locality,
                        geo_id=geo_id,
                        retrieved_at=retrieved_at,
                    )

        # Pass 2: taluk/block match ONLY if caller did not supply a specific village, OR entry itself has no village restriction
        if block_taluk_terms:
            for entry in valid_entries:
                has_specific_villages = bool(str(entry.get("village_panchayath") or "").strip())
                if locality_terms and has_specific_villages:
                    continue
                entry_taluk_terms = _expand_locality_terms([entry.get("taluk"), entry.get("block")])
                if entry_taluk_terms and (block_taluk_terms & entry_taluk_terms):
                    # A village-scoped entry matched only by taluk represents partial
                    # village coverage, never whole-taluk measured data.
                    is_exact = (not locality_terms) and not has_specific_villages
                    return self._format_registry_survey_result(
                        reg_survey,
                        entry,
                        norm_dist=norm_dist,
                        scope="BLOCK_TALUK",
                        spatial_resolution="BLOCK_TALUK",
                        is_exact_match=is_exact,
                        requested_locality=requested_locality,
                        geo_id=geo_id,
                        retrieved_at=retrieved_at,
                    )

        return None

    @staticmethod
    def _format_db_survey_result(
        row: DistrictSoilSurvey,
        *,
        scope: str,
        spatial_resolution: str,
        is_exact_match: bool,
        requested_locality: Optional[str],
        geo_id: Optional[str],
        retrieved_at: str,
    ) -> Dict[str, Any]:
        pub_date = row.tested_at.date().isoformat() if row.tested_at else None
        matched_locality = row.village_panchayath or row.taluk_block
        limitations = [
            "Official local soil survey aggregate; field-specific laboratory Soil Health Card takes precedence.",
        ]
        if scope == "BLOCK_TALUK":
            limitations.append(
                f"Block/taluk-level survey ({row.taluk_block}); plot-level soil chemistry may vary."
            )
            if row.village_panchayath and str(row.village_panchayath).strip():
                limitations.append(
                    f"Survey represents sampled panchayath(s) '{row.village_panchayath}' within the taluk, "
                    "not measured data for the entire taluk."
                )
        return {
            "status": "AVAILABLE",
            "source_classification": "DISTRICT_SURVEY_ESTIMATE",
            "measurement_type": "DISTRICT_SURVEY_ESTIMATE",
            "evidence_type": "SURVEYED",
            "data_quality": DataQuality.ESTIMATED.value,
            "source": f"{row.surveyor_name or 'District Soil Survey'} ({matched_locality})",
            "spatial_resolution": spatial_resolution,
            "is_plot_specific": False,
            "geographic_coverage": {
                "scope": scope,
                "state": row.state,
                "district": row.district,
                "taluk": row.taluk_block,
                "matched_locality": matched_locality,
                "requested_locality": requested_locality,
                "geo_id": geo_id,
                "is_exact_match": is_exact_match,
            },
            "observation_date": pub_date,
            "measurement_or_publication_date": pub_date,
            "retrieved_at": retrieved_at,
            "confidence": "MEDIUM" if is_exact_match else "LOW",
            "limitations": limitations,
            "ph_level": row.ph_level,
            "organic_carbon_percent": row.organic_carbon_percent,
            "nitrogen_kg_per_hectare": row.nitrogen_kg_per_hectare,
            "phosphorus_kg_per_hectare": row.phosphorus_kg_per_hectare,
            "potassium_kg_per_hectare": row.potassium_kg_per_hectare,
            "electrical_conductivity_ec": row.electrical_conductivity_ec,
            "soil_texture": row.soil_type,
        }

    @staticmethod
    def _format_registry_survey_result(
        reg_survey: Dict[str, Any],
        entry: Dict[str, Any],
        *,
        norm_dist: str,
        scope: str,
        spatial_resolution: str,
        is_exact_match: bool,
        requested_locality: Optional[str],
        geo_id: Optional[str],
        retrieved_at: str,
    ) -> Dict[str, Any]:
        authority = reg_survey.get("survey_authority") or "Regional Soil Survey Registry"
        pub_date = reg_survey.get("last_updated")
        taluk_name = entry.get("taluk") or norm_dist
        vill_name = entry.get("village_panchayath")
        matched_locality = f"{vill_name} ({taluk_name})" if vill_name else taluk_name
        limitations = [
            "Official local soil survey baseline; field-specific laboratory Soil Health Card recommended for nutrient dosing.",
        ]
        if scope == "BLOCK_TALUK":
            limitations.append(
                f"Taluk-level survey covering representative panchayaths ({vill_name or taluk_name}); plot-level variation may differ."
            )
            if vill_name and not is_exact_match:
                limitations.append(
                    f"Survey data covers village/panchayath scope '{vill_name}' within the taluk only; "
                    "it is not whole-taluk measured data."
                )
        return {
            "status": "AVAILABLE",
            "source_classification": "DISTRICT_SURVEY_ESTIMATE",
            "measurement_type": "DISTRICT_SURVEY_ESTIMATE",
            "evidence_type": "SURVEYED",
            "data_quality": DataQuality.ESTIMATED.value,
            "source": f"{authority} ({matched_locality})",
            "spatial_resolution": spatial_resolution,
            "is_plot_specific": False,
            "geographic_coverage": {
                "scope": scope,
                "state": reg_survey.get("state"),
                "district": reg_survey.get("district") or norm_dist,
                "taluk": taluk_name,
                "matched_locality": vill_name or taluk_name,
                "requested_locality": requested_locality,
                "geo_id": entry.get("geo_id") or geo_id,
                "is_exact_match": is_exact_match,
            },
            "observation_date": pub_date,
            "measurement_or_publication_date": pub_date,
            "retrieved_at": retrieved_at,
            "confidence": "MEDIUM" if is_exact_match else "LOW",
            "limitations": limitations,
            "ph_level": entry.get("ph_level"),
            "organic_carbon_percent": entry.get("organic_carbon_percent"),
            "nitrogen_kg_per_hectare": entry.get("nitrogen_kg_ha"),
            "phosphorus_kg_per_hectare": entry.get("phosphorus_kg_ha"),
            "potassium_kg_per_hectare": entry.get("potassium_kg_ha"),
            "soil_texture": entry.get("predominant_soil_type"),
        }

    def resolve_soil_with_provenance(
        self,
        db: Optional[Session],
        *,
        farmer_profile_id: Optional[int] = None,
        plot_id: Optional[int] = None,
        state: Optional[str] = None,
        district: Optional[str] = None,
        taluk: Optional[str] = None,
        block: Optional[str] = None,
        panchayat: Optional[str] = None,
        village: Optional[str] = None,
        geo_id: Optional[str] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        coordinate_source: Optional[str] = None,
        allow_remote_soilgrids: bool = False,
        allow_survey_fallback: bool = True,
        allow_geospatial_fallback: bool = True,
    ) -> Dict[str, Any]:
        """
        Resolve farm/plot soil intelligence strictly by evidence tier:
        1. Matching farm/plot-specific FarmerSoilHealthCard (MEASURED lab record)
        2. Matching official local soil survey matching exact locality / block / alias (SURVEYED)
        3. Location-matched SoilGrids v2.0 250m spatial estimate on actual coordinates (ESTIMATED)
        4. Explicit INSUFFICIENT_DATA / agricultural office soil-testing workflow
        """
        now_iso = datetime.now(timezone.utc).isoformat()
        eff_lat = latitude
        eff_lon = longitude
        eff_coord_source = coordinate_source
        requested_plot_id = plot_id
        coord_plot_id: Optional[int] = None
        verified_plot_coords = False
        ambiguous_plot_shcs = False

        # 0. Resolve coordinates strictly from verified plot geometry.
        #    An explicitly requested plot without coordinates never inherits
        #    FarmerProfile or district-centroid coordinates as plot-specific data.
        #    Profile-inherited coordinates (marked via coordinate_source) must not
        #    block resolution of the farmer's single coordinate-bearing plot;
        #    explicitly caller-supplied coordinates always win.
        profile_scoped_coords = str(eff_coord_source or "").strip().upper() in {
            "FARMER_PROFILE",
            "PROFILE_COORDINATES",
            "FARMER_PROFILE_COORDINATES",
            "PROFILE",
        }
        caller_coords_explicit = is_valid_coordinates(eff_lat, eff_lon) and not profile_scoped_coords
        if db is not None and farmer_profile_id is not None:
            if requested_plot_id is not None:
                selected_plot = (
                    db.query(AgriculturalPlot)
                    .filter(
                        AgriculturalPlot.id == requested_plot_id,
                        AgriculturalPlot.farmer_profile_id == farmer_profile_id,
                    )
                    .first()
                )
                if selected_plot is not None and is_valid_coordinates(selected_plot.latitude, selected_plot.longitude):
                    eff_lat = float(selected_plot.latitude)
                    eff_lon = float(selected_plot.longitude)
                    eff_coord_source = "PLOT_COORDINATES"
                    coord_plot_id = selected_plot.id
                    verified_plot_coords = True
            elif not caller_coords_explicit:
                plots = (
                    db.query(AgriculturalPlot)
                    .filter(AgriculturalPlot.farmer_profile_id == farmer_profile_id)
                    .order_by(AgriculturalPlot.id.asc())
                    .all()
                )
                coord_plots = [p for p in plots if is_valid_coordinates(p.latitude, p.longitude)]
                if len(coord_plots) == 1:
                    eff_lat = float(coord_plots[0].latitude)
                    eff_lon = float(coord_plots[0].longitude)
                    eff_coord_source = "PLOT_COORDINATES"
                    coord_plot_id = coord_plots[0].id
                    verified_plot_coords = True

        norm_state = normalize_state_name(state) if state else ""
        norm_dist = normalize_district_name(district) if district else ""

        # Resolve M8.1 aliases & hierarchy if locality info is present
        locality_terms = _expand_locality_terms([village, panchayat])
        block_taluk_terms = _expand_locality_terms([taluk, block])
        resolved_geo_id = geo_id
        requested_locality = village or panchayat or block or taluk
        geo_res = None

        if village or panchayat or block or taluk:
            geo_res = geographic_master_service.resolve_location(
                db,
                locality_name=village or panchayat or block or taluk,
                district=norm_dist or None,
                state=norm_state or None,
                latitude=eff_lat if is_valid_coordinates(eff_lat, eff_lon) else None,
                longitude=eff_lon if is_valid_coordinates(eff_lat, eff_lon) else None,
            )
            if geo_res.status == "RESOLVED" and geo_res.location is not None:
                if not resolved_geo_id:
                    resolved_geo_id = geo_res.location.geo_id
                if not norm_dist and geo_res.location.district:
                    norm_dist = normalize_district_name(geo_res.location.district)
                if not norm_state and geo_res.location.state:
                    norm_state = normalize_state_name(geo_res.location.state)
                if geo_res.location.geo_type in ("VILLAGE", "GRAMA_PANCHAYAT", "MUNICIPALITY"):
                    locality_terms.update(_expand_locality_terms([geo_res.location.official_name]))
                    for node_raw in geographic_master_service._load_nodes(db):
                        if str(
                            geographic_master_service._get_field(node_raw, "verification_status") or ""
                        ).strip().upper() != "VERIFIED":
                            continue
                        gid = geographic_master_service._get_field(node_raw, "geo_id")
                        if gid == geo_res.location.geo_id:
                            aliases = geographic_master_service._get_field(node_raw, "aliases") or []
                            locality_terms.update(_expand_locality_terms(aliases))
                            break
                for parent in geo_res.parent_chain:
                    if parent.geo_type in ("BLOCK", "TALUK"):
                        block_taluk_terms.update(_expand_locality_terms([parent.official_name]))

        # Reconcile a caller-supplied geo_id with verified geographic-master
        # evidence: an unverifiable or contradictory ID is dropped (or replaced
        # by the verified resolution) so it can neither anchor geographic
        # coverage nor authorize a soil-survey match.
        if resolved_geo_id:
            # Only explicitly VERIFIED records may corroborate or contradict a
            # caller-supplied geo_id; NULL/blank/UNVERIFIED nodes are invisible
            # to the entire resolution path.
            nodes = [
                n
                for n in geographic_master_service._load_nodes(db)
                if str(
                    geographic_master_service._get_field(n, "verification_status") or ""
                ).strip().upper()
                == "VERIFIED"
            ]
            by_id = {
                geographic_master_service._get_field(n, "geo_id"): n for n in nodes
            }
            caller_raw = by_id.get(resolved_geo_id)
            caller_verified = caller_raw is not None
            if not caller_verified:
                resolved_geo_id = None
            elif (
                geo_res is not None
                and geo_res.status == "RESOLVED"
                and geo_res.location is not None
            ):
                resolved_ids = {
                    geo_res.location.geo_id,
                    *(c.geo_id for c in geo_res.parent_chain),
                }
                caller_chain = geographic_master_service._build_parent_chain(caller_raw, by_id)
                caller_ids = {resolved_geo_id, *(c.geo_id for c in caller_chain)}
                if resolved_geo_id not in resolved_ids and geo_res.location.geo_id not in caller_ids:
                    resolved_geo_id = geo_res.location.geo_id
            else:
                # No locality resolution corroborates the ID: the verified node's
                # own recorded state/district must not contradict the request.
                node_state = normalize_state_name(
                    str(geographic_master_service._get_field(caller_raw, "state") or "")
                )
                node_district = normalize_district_name(
                    str(geographic_master_service._get_field(caller_raw, "district") or "")
                )
                if (norm_state and node_state and node_state != norm_state) or (
                    norm_dist and node_district and node_district != norm_dist
                ):
                    resolved_geo_id = None

        # Tier 1: Matching farm/plot Soil Health Card laboratory observation
        if db is not None and farmer_profile_id is not None:
            q = db.query(FarmerSoilHealthCard).filter(
                FarmerSoilHealthCard.farmer_profile_id == farmer_profile_id
            )
            # Single query; plot eligibility is enforced in Python so SHC
            # filtering stays bound to verified plot evidence.
            cards = (
                q.order_by(
                    FarmerSoilHealthCard.issue_date.desc().nulls_last(),
                    FarmerSoilHealthCard.id.desc(),
                ).all()
            )
            if requested_plot_id is not None:
                # SHC filtering is bound to the explicitly requested plot only;
                # coordinate-selected plots must never restrict or leak SHC across plots.
                shc = next(
                    (c for c in cards if c.plot_id == requested_plot_id), None
                )
                if shc is None:
                    # Only fall back to an unbound profile-level SHC; never cross-bind another plot's SHC
                    shc = next((c for c in cards if c.plot_id is None), None)
            else:
                # No explicit plot_id: a plot-bound SHC is eligible only when it
                # cannot be confused with another plot's evidence. Cards bound to
                # the coordinate-selected plot (or to a single unambiguous plot
                # when no plot coordinates exist) may be used; cards spanning
                # multiple plots are ambiguous and never arbitrarily selected.
                bound_plot_ids = {c.plot_id for c in cards if c.plot_id is not None}
                if coord_plot_id is not None:
                    eligible_plot_ids = {coord_plot_id}
                elif len(bound_plot_ids) == 1:
                    eligible_plot_ids = set(bound_plot_ids)
                else:
                    eligible_plot_ids = set()
                ambiguous_plot_shcs = bool(bound_plot_ids - eligible_plot_ids)
                shc = next(
                    (
                        c
                        for c in cards
                        if c.plot_id is None or c.plot_id in eligible_plot_ids
                    ),
                    None,
                )

            if shc is not None:
                obs_date = shc.issue_date.date().isoformat() if shc.issue_date else None
                shc_limitations = [
                    "SHC N/P/K ratings are qualitative laboratory categories (LOW/MEDIUM/HIGH).",
                ]
                if obs_date is None:
                    shc_limitations.append("Laboratory issue date was not recorded on this Soil Health Card.")
                if shc.organic_carbon_percent is None:
                    shc_limitations.append("Organic carbon % was not reported on this Soil Health Card.")
                return {
                    "status": "AVAILABLE",
                    "source_classification": "FARMER_LABORATORY",
                    "measurement_type": "FARMER_LABORATORY",
                    "evidence_type": "MEASURED",
                    "data_quality": DataQuality.FARMER_PROVIDED.value,
                    "source": shc.testing_lab_name or "Farmer Soil Health Card",
                    "spatial_resolution": "FARM_PLOT",
                    "is_plot_specific": shc.plot_id is not None,
                    "geographic_coverage": {
                        "scope": "FARM_PLOT" if shc.plot_id is not None else "FARM_PROFILE",
                        "state": norm_state or state,
                        "district": norm_dist or district,
                        "locality": requested_locality,
                        "geo_id": resolved_geo_id,
                        "farmer_profile_id": farmer_profile_id,
                        "plot_id": shc.plot_id,
                        "is_exact_match": True,
                    },
                    "observation_date": obs_date,
                    "measurement_or_publication_date": obs_date,
                    "retrieved_at": now_iso,
                    "confidence": "HIGH" if obs_date else "MEDIUM",
                    "limitations": shc_limitations,
                    "ph_level": shc.ph_level,
                    "organic_carbon_percent": shc.organic_carbon_percent,
                    "nitrogen_status": shc.nitrogen_status,
                    "phosphorus_status": shc.phosphorus_status,
                    "potassium_status": shc.potassium_status,
                    "soil_texture": None,
                }

        # Tier 2: Matching official local soil survey (no district-wide .first() or taluks[0] fallback)
        if allow_survey_fallback and norm_dist:
            survey_match = self._resolve_local_survey_match(
                db,
                state=norm_state or state,
                norm_dist=norm_dist,
                locality_terms=locality_terms,
                block_taluk_terms=block_taluk_terms,
                geo_id=resolved_geo_id,
                requested_locality=requested_locality,
                retrieved_at=now_iso,
            )
            if survey_match is not None:
                return survey_match

        # Tier 3: Location-matched geospatial estimate (SoilGrids v2.0 at verified coordinates)
        is_centroid = _is_district_centroid_coordinate(
            eff_lat,
            eff_lon,
            norm_dist or district,
            coordinate_source=eff_coord_source,
        )
        plot_requested = (
            requested_plot_id is not None
            or coord_plot_id is not None
            or eff_coord_source == "DISTRICT_CENTROID"
        )
        coverage_plot_id = coord_plot_id if coord_plot_id is not None else requested_plot_id
        if (
            allow_geospatial_fallback
            and is_valid_coordinates(eff_lat, eff_lon)
            and not (is_centroid and plot_requested)
        ):
            sg = self.get_or_fetch_soilgrids(
                db,
                latitude=eff_lat,  # type: ignore[arg-type]
                longitude=eff_lon,  # type: ignore[arg-type]
                state=norm_state or state,
                district=norm_dist or district,
                allow_remote=allow_remote_soilgrids,
            )
            if sg is not None:
                limitations = [
                    "ISRIC SoilGrids v2.0 is a 250m spatial model estimate, not a laboratory measurement.",
                    "SoilGrids Nitrogen represents Total Nitrogen (cg/kg) and is not converted to plant-available kg/ha.",
                ]
                if is_centroid:
                    limitations.append(
                        "Coordinates match the district centroid reference point; this estimate is NOT plot-specific."
                    )
                elif requested_plot_id is not None and not verified_plot_coords:
                    limitations.append(
                        "The requested plot has no verified coordinates; this is a coordinate-scoped estimate, not plot-specific data."
                    )
                return {
                    "status": "AVAILABLE",
                    "source_classification": "SOILGRIDS_SPATIAL_ESTIMATE",
                    "measurement_type": "SOILGRIDS_SPATIAL_ESTIMATE",
                    "evidence_type": "ESTIMATED",
                    "data_quality": DataQuality.ESTIMATED.value,
                    "source": sg.official_source,
                    "depth_cm": sg.depth_cm,
                    "spatial_resolution": "DISTRICT_CENTROID_250M" if is_centroid else sg.spatial_resolution,
                    "is_plot_specific": (not is_centroid) and verified_plot_coords,
                    "geographic_coverage": {
                        "scope": (
                            "DISTRICT_CENTROID"
                            if is_centroid
                            else ("PLOT_COORDINATE_250M" if verified_plot_coords else "COORDINATE_250M")
                        ),
                        "state": norm_state or state,
                        "district": norm_dist or district,
                        "locality": requested_locality,
                        "geo_id": resolved_geo_id,
                        "plot_id": coverage_plot_id,
                        "latitude": sg.latitude,
                        "longitude": sg.longitude,
                        "coordinate_source": eff_coord_source,
                        "spatial_resolution": sg.spatial_resolution,
                        "depth_cm": sg.depth_cm,
                        "is_district_centroid": is_centroid,
                    },
                    "observation_date": None,
                    "measurement_or_publication_date": None,
                    "retrieved_at": sg.fetched_at.isoformat() if sg.fetched_at else now_iso,
                    "confidence": "LOW",
                    "limitations": limitations,
                    "ph_level": sg.ph_level,
                    "organic_carbon_percent": sg.organic_carbon_percent,
                    "total_nitrogen_cg_per_kg": sg.total_nitrogen_cg_per_kg,
                    "total_nitrogen_unit": sg.total_nitrogen_unit,
                    "nitrogen_kg_per_hectare": None,
                    "clay_percent": sg.clay_percent,
                    "sand_percent": sg.sand_percent,
                    "soil_texture": sg.soil_texture,
                }

        # Tier 4: Explicit INSUFFICIENT_DATA & Agricultural Office soil-testing workflow
        insufficient_limitations = [
            "No farm Soil Health Card, location-matched local soil survey, or plot-level spatial estimate is available.",
        ]
        if ambiguous_plot_shcs:
            insufficient_limitations.append(
                "Soil Health Cards are bound to multiple farm plots; specify plot_id to select plot-specific evidence."
            )
        if is_centroid and plot_requested:
            insufficient_limitations.append(
                "Only district-centroid coordinates were present; withheld to avoid presenting district averages as plot-specific."
            )
        insufficient_limitations.append(
            "Submit a Soil Health Card or test soil at the nearest Krishi Bhavan / KVK Soil Testing Lab."
        )
        return {
            "status": "INSUFFICIENT_DATA",
            "source_classification": "UNAVAILABLE",
            "measurement_type": "UNAVAILABLE",
            "evidence_type": "UNAVAILABLE",
            "data_quality": DataQuality.UNAVAILABLE.value,
            "source": None,
            "spatial_resolution": None,
            "is_plot_specific": False,
            "geographic_coverage": {
                "scope": "UNRESOLVED",
                "state": norm_state or state,
                "district": norm_dist or district,
                "locality": requested_locality,
                "geo_id": resolved_geo_id,
                "plot_id": coverage_plot_id,
                "is_exact_match": False,
            },
            "observation_date": None,
            "measurement_or_publication_date": None,
            "retrieved_at": now_iso,
            "confidence": "INSUFFICIENT",
            "recommended_action": "AGRICULTURAL_OFFICE_SOIL_TEST",
            "limitations": insufficient_limitations,
            "ph_level": None,
            "organic_carbon_percent": None,
            "nitrogen_kg_per_hectare": None,
            "total_nitrogen_cg_per_kg": None,
        }


soil_ingestor = SoilIngestor()
