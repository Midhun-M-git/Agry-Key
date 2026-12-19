"""Agricultural Reference Data, Provenance Registry, and Evidence Resolution Service.

Provides documented Kerala / Palakkad crop agronomic profiles, official statistical
sources metadata, ICAR Soil Health Card critical limits, and read-only resolution
of verified regional soil/climate records from existing DB and registry files.

Strictly avoids fabricating observations or presenting synthetic defaults as live data.
"""

from dataclasses import dataclass, field
import copy
import logging
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.intelligence.constants import COMMODITY_ALIASES, DataQuality, ValidationStatus
from app.intelligence.ingestion.soil_ingestor import soil_ingestor
from app.intelligence.processing.normalizer import normalize_district_name, normalize_state_name
from app.models.climate import WeatherObservation
from app.intelligence.processing.evidence import today_ist
from datetime import timedelta
from app.models.economics import CropCost, CropSuitability

logger = logging.getLogger(__name__)


# Official ICAR Soil Health Card critical thresholds (soilhealth.dac.gov.in)
ICAR_SHC_LIMITS: Dict[str, Dict[str, Tuple[float, float]]] = {
    # (low_upper_bound, high_lower_bound)
    "organic_carbon_pct": {"low_lt": 0.50, "high_gt": 0.75},
    "nitrogen_kg_ha": {"low_lt": 280.0, "high_gt": 560.0},
    "phosphorus_kg_ha": {"low_lt": 10.0, "high_gt": 25.0},
    "potassium_kg_ha": {"low_lt": 120.0, "high_gt": 280.0},
}


# Official data source metadata registry (Step 4 audit & attribution)
OFFICIAL_DATA_SOURCES: List[Dict[str, Any]] = [
    {
        "source_id": "kau_pop",
        "name": "Kerala Agricultural University (KAU) — Package of Practices Recommendations: Crops",
        "url": "https://kau.in",
        "availability": "Public documentation (HTML/PDF editions)",
        "geographic_coverage": "Kerala (including Palakkad agro-ecological zones)",
        "date_range": "15th Edition / current KAU PoP recommendations",
        "licensing": "Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0); mandatory KAU citation",
        "used_in": ["crop_suitability_service", "yield_estimation_service"],
    },
    {
        "source_id": "des_kerala_ecostat",
        "name": "Department of Economics & Statistics, Government of Kerala (DES / EARAS Agricultural Statistics)",
        "url": "https://ecostat.kerala.gov.in",
        "availability": "Published annual Area, Production & Productivity reports and Kerala Data Portal (https://dataportal.kerala.gov.in/)",
        "geographic_coverage": "Kerala state & district-level (Palakkad covered)",
        "date_range": "Annual EARAS fiscal-year series",
        "licensing": "Government of Kerala / Crown-State copyright; analytical use requires explicit DES Kerala attribution; commercial bulk redistribution restricted",
        "used_in": ["yield_estimation_service", "agricultural_data_service"],
    },
    {
        "source_id": "icar_shc",
        "name": "ICAR / Ministry of Agriculture — Soil Health Card (SHC) Critical Limits & STCR Guidelines",
        "url": "https://soilhealth.dac.gov.in",
        "availability": "Published Soil Testing Laboratory (STL) interpretation standards & portal",
        "geographic_coverage": "All India (including Palakkad District Soil Testing Lab, Pattambi)",
        "date_range": "Standard national STL rating limits (N, P, K, OC)",
        "licensing": "Public government agricultural advisory framework; attribution to ICAR / DAC&FW",
        "used_in": ["crop_suitability_service"],
    },
    {
        "source_id": "icar_research",
        "name": "Indian Council of Agricultural Research (ICAR) — Regional Crop Productivity & Soil Acidity Research",
        "url": "https://icar.org.in",
        "availability": "Published research bulletins and rice/tuber productivity briefs",
        "geographic_coverage": "India / Kerala agro-climatic zones",
        "date_range": "Multi-year research publications",
        "licensing": "ICAR open research attribution",
        "used_in": ["crop_suitability_service", "yield_estimation_service"],
    },
    {
        "source_id": "imd_palakkad",
        "name": "India Meteorological Department (IMD) — Regional Climatological Normals (Palakkad)",
        "url": "https://mausam.imd.gov.in",
        "availability": "District climatological normals & Pune Data Supply Portal (https://dsp.imdpune.gov.in)",
        "geographic_coverage": "Palakkad station & Kerala subdivisions (SW Monsoon ~1,572 mm; NE Monsoon ~355-428 mm)",
        "date_range": "Long-Period Averages (1971-2020 rainfall / 1991-2020 temperature normals)",
        "licensing": "IMD / MoES Government of India attribution; raw gridded/station bulk supply subject to IMD DSP terms",
        "used_in": ["crop_suitability_service", "yield_estimation_service"],
    },
    {
        "source_id": "regional_soil_survey_kau",
        "name": "Local District Soil Survey Registry (KAU & Dept. of Soil Survey & Soil Conservation — Palakkad)",
        "url": "https://kau.in",
        "availability": "Bundled verified taluk-level soil survey JSON (`palakkad/soil_survey.json`) & FarmerSoilHealthCard DB",
        "geographic_coverage": "Palakkad (Alathur, Chittur, Palakkad, Ottapalam, Mannarkkad, Pattambi)",
        "date_range": "Updated 2026-03-25",
        "licensing": "Estimated regional baseline only; clearly labeled ESTIMATED when farmer SHC is absent",
        "used_in": ["agricultural_data_service", "crop_suitability_service"],
    },
]


@dataclass(frozen=True)
class CropAgronomicProfile:
    """Documented crop agronomic suitability envelope and Kerala/Palakkad yield baseline."""

    crop_id: str
    crop_name: str
    canonical_market_name: str
    category: str
    preferred_soils: Tuple[str, ...]
    tolerable_soils: Tuple[str, ...]
    ph_optimal: Tuple[float, float]
    ph_tolerable: Tuple[float, float]
    nutrient_demand: str  # HIGH, MEDIUM, LOW
    water_requirement: str  # HIGH, MEDIUM, LOW
    drainage_preference: str  # WELL_DRAINED, MODERATE, SUBMERGENCE_TOLERANT
    irrigation_essential: bool
    rainfall_optimal_mm: Tuple[float, float]  # seasonal / cycle mm
    rainfall_tolerable_mm: Tuple[float, float]
    temp_optimal_c: Tuple[float, float]
    temp_tolerable_c: Tuple[float, float]
    humidity_optimal_pct: Tuple[float, float]
    suitable_seasons: Tuple[str, ...]
    secondary_seasons: Tuple[str, ...]
    min_recommended_area_ha: float
    # Documented Kerala / Palakkad yield baseline (tonnes / hectare)
    baseline_yield_min_t_ha: Optional[float]
    baseline_yield_point_t_ha: Optional[float]
    baseline_yield_max_t_ha: Optional[float]
    yield_data_sufficiency: str  # SUFFICIENT, PARTIAL, INSUFFICIENT
    yield_notes: str
    acidity_management_note: str
    source_ids: Tuple[str, ...] = field(default_factory=tuple)
    source_citations: Tuple[str, ...] = field(default_factory=tuple)


# Documented profiles grounded in KAU Package of Practices, DES Kerala (EARAS), and ICAR
KERALA_PALAKKAD_CROP_CATALOG: Dict[str, CropAgronomicProfile] = {
    "paddy": CropAgronomicProfile(
        crop_id="paddy",
        crop_name="Paddy",
        canonical_market_name=COMMODITY_ALIASES.get("paddy", "Paddy (Dhan) Common"),
        category="CEREAL",
        preferred_soils=("ALLUVIAL", "RIVERINE_ALLUVIAL", "CLAY", "CLAY_LOAM", "BLACK_COTTON_SOIL"),
        tolerable_soils=("LATERITE", "RED_LOAMY", "SANDY_LOAM"),
        ph_optimal=(5.5, 6.5),
        ph_tolerable=(4.8, 7.5),
        nutrient_demand="MEDIUM",
        water_requirement="HIGH",
        drainage_preference="SUBMERGENCE_TOLERANT",
        irrigation_essential=True,
        rainfall_optimal_mm=(1000.0, 2000.0),
        rainfall_tolerable_mm=(650.0, 2800.0),
        temp_optimal_c=(22.0, 32.0),
        temp_tolerable_c=(18.0, 37.0),
        humidity_optimal_pct=(65.0, 90.0),
        suitable_seasons=("VIRIPPU", "MUNDAKAN", "KHARIF", "RABI"),
        secondary_seasons=("PUNCHA", "SUMMER"),
        min_recommended_area_ha=0.10,
        baseline_yield_min_t_ha=2.2,
        baseline_yield_point_t_ha=2.85,
        baseline_yield_max_t_ha=3.5,
        yield_data_sufficiency="SUFFICIENT",
        yield_notes="DES Kerala & ICAR Palakkad average rice productivity ranges ~2.2-3.5 t/ha across Virippu/Mundakan/Puncha depending on HYVs and irrigation.",
        acidity_management_note="KAU recommends liming when pH < 5.5 (150 kg/ha lime + rice husk ash 500 kg/ha in iron-toxic laterite wetlands).",
        source_ids=("des_kerala_ecostat", "kau_pop", "icar_research"),
        source_citations=(
            "DES Kerala (EARAS) Palakkad Paddy Productivity (2.5-3.5 t/ha)",
            "ICAR Rice Productivity Benchmark (2.2-2.8 t/ha)",
            "KAU Package of Practices Recommendations: Crops (Rice)",
        ),
    ),
    "banana": CropAgronomicProfile(
        crop_id="banana",
        crop_name="Banana",
        canonical_market_name=COMMODITY_ALIASES.get("banana", "Banana"),
        category="FRUIT",
        preferred_soils=("ALLUVIAL", "RIVERINE_ALLUVIAL", "RED_LOAMY", "CLAY_LOAM"),
        tolerable_soils=("LATERITE", "SANDY_LOAM", "BLACK_COTTON_SOIL", "LOAM", "LOAMY"),
        ph_optimal=(5.5, 6.5),
        ph_tolerable=(5.0, 7.5),
        nutrient_demand="HIGH",
        water_requirement="HIGH",
        drainage_preference="MODERATE",
        irrigation_essential=True,
        rainfall_optimal_mm=(1200.0, 2200.0),
        rainfall_tolerable_mm=(800.0, 2800.0),
        temp_optimal_c=(22.0, 32.0),
        temp_tolerable_c=(16.0, 38.0),
        humidity_optimal_pct=(60.0, 85.0),
        suitable_seasons=("VIRIPPU", "MUNDAKAN", "ALL_SEASON", "KHARIF"),
        secondary_seasons=("PUNCHA", "SUMMER", "RABI"),
        min_recommended_area_ha=0.04,
        baseline_yield_min_t_ha=20.0,
        baseline_yield_point_t_ha=25.0,
        baseline_yield_max_t_ha=30.0,
        yield_data_sufficiency="SUFFICIENT",
        yield_notes="DES Kerala district averages for Banana & Plantains in irrigated Palakkad tracts typically range 20-30 t/ha depending on Nendran vs Poovan/Palayamthodan.",
        acidity_management_note="KAU advises 500 g to 1 kg lime per pit + 10-15 kg cow dung before planting in acidic Kerala soils (ideal pH 5.0-6.1+).",
        source_ids=("des_kerala_ecostat", "kau_pop"),
        source_citations=(
            "DES Kerala (EARAS) Palakkad Banana Productivity (20-30 t/ha)",
            "KAU Package of Practices Recommendations: Crops (Banana)",
            "TNAU Banana soil and drainage: https://www.agritech.tnau.ac.in/expert_system/banana/cultivation.html",
        ),
    ),
    "coconut": CropAgronomicProfile(
        crop_id="coconut",
        crop_name="Coconut",
        canonical_market_name=COMMODITY_ALIASES.get("coconut", "Coconut"),
        category="PLANTATION",
        preferred_soils=("LATERITE", "ALLUVIAL", "RED_LOAMY", "SANDY_LOAM", "COASTAL_SANDY"),
        tolerable_soils=("RIVERINE_ALLUVIAL", "BLACK_COTTON_SOIL"),
        ph_optimal=(5.5, 7.0),
        ph_tolerable=(5.0, 8.0),
        nutrient_demand="MEDIUM",
        water_requirement="MEDIUM",
        drainage_preference="WELL_DRAINED",
        irrigation_essential=False,
        rainfall_optimal_mm=(1300.0, 2500.0),
        rainfall_tolerable_mm=(900.0, 3200.0),
        temp_optimal_c=(24.0, 32.0),
        temp_tolerable_c=(20.0, 38.0),
        humidity_optimal_pct=(60.0, 85.0),
        suitable_seasons=("PERENNIAL", "ALL_SEASON", "VIRIPPU", "MUNDAKAN", "KHARIF", "RABI"),
        secondary_seasons=("PUNCHA", "SUMMER"),
        min_recommended_area_ha=0.10,
        # DES Kerala officially reports Coconut in nuts/ha (7,000-10,000 nuts/ha/yr) rather than direct t/ha
        # Using conservative documented whole-nut/copra weight equivalents strictly flagged as PARTIAL/LOW weight precision
        baseline_yield_min_t_ha=None,
        baseline_yield_point_t_ha=None,
        baseline_yield_max_t_ha=None,
        yield_data_sufficiency="INSUFFICIENT",
        yield_notes=(
            "DES Kerala reports Coconut yield in nuts/ha (7,000-10,000 nuts/ha/yr in Kerala/Palakkad), not standardized tonnes/ha; "
            "tonnes/ha weight depends on variety nut mass and copra conversion and is not fabricated without variety/nut-weight data."
        ),
        acidity_management_note="KAU advises 1 kg lime or dolomite per adult palm/year (or 0.5 kg lime + 0.5 kg MgSO4) during April-May.",
        source_ids=("des_kerala_ecostat", "kau_pop"),
        source_citations=(
            "DES Kerala Coconut Productivity (7,000-10,000 nuts/ha/yr — unit mismatch with tonnes/ha noted)",
            "KAU Package of Practices Recommendations: Crops (Coconut)",
        ),
    ),
    "groundnut": CropAgronomicProfile(
        crop_id="groundnut",
        crop_name="Groundnut",
        canonical_market_name="Groundnut",
        category="OILSEED",
        preferred_soils=("SANDY_LOAM", "RED_LOAMY", "BLACK_COTTON_SOIL"),
        tolerable_soils=("LATERITE", "ALLUVIAL"),
        ph_optimal=(6.0, 7.5),
        ph_tolerable=(5.5, 8.0),
        nutrient_demand="LOW",
        water_requirement="LOW",
        drainage_preference="WELL_DRAINED",
        irrigation_essential=False,
        rainfall_optimal_mm=(500.0, 1000.0),
        rainfall_tolerable_mm=(400.0, 1400.0),
        temp_optimal_c=(25.0, 32.0),
        temp_tolerable_c=(20.0, 38.0),
        humidity_optimal_pct=(50.0, 75.0),
        suitable_seasons=("PUNCHA", "SUMMER", "RABI"),
        secondary_seasons=("VIRIPPU", "KHARIF"),
        min_recommended_area_ha=0.08,
        baseline_yield_min_t_ha=1.1,
        baseline_yield_point_t_ha=1.25,
        baseline_yield_max_t_ha=1.4,
        yield_data_sufficiency="PARTIAL",
        yield_notes="KAU / KVK Kerala summer rice-fallow & Chittur dry-tract trials indicate ~1.1-1.4 t/ha; district-wide DES annual series is limited.",
        acidity_management_note="Sensitive to strongly acidic/crusting soils; KAU recommends lime @ 2 t/ha + compost in acidic tracts.",
        source_ids=("kau_pop", "icar_research"),
        source_citations=(
            "KAU / KVK Rice-Fallow Groundnut Trials (1.1-1.4 t/ha)",
            "Palakkad Chittur Black Cotton / Red Loamy Groundnut Belt",
        ),
    ),
    "vegetables": CropAgronomicProfile(
        crop_id="vegetables",
        crop_name="Vegetables",
        canonical_market_name="Vegetables",
        category="HORTICULTURE",
        preferred_soils=("ALLUVIAL", "RIVERINE_ALLUVIAL", "RED_LOAMY", "SANDY_LOAM"),
        tolerable_soils=("LATERITE", "CLAY_LOAM"),
        ph_optimal=(5.8, 6.8),
        ph_tolerable=(5.2, 7.5),
        nutrient_demand="HIGH",
        water_requirement="MEDIUM",
        drainage_preference="WELL_DRAINED",
        irrigation_essential=True,
        rainfall_optimal_mm=(600.0, 1400.0),
        rainfall_tolerable_mm=(400.0, 2000.0),
        temp_optimal_c=(22.0, 30.0),
        temp_tolerable_c=(18.0, 35.0),
        humidity_optimal_pct=(55.0, 80.0),
        suitable_seasons=("MUNDAKAN", "PUNCHA", "RABI", "SUMMER", "ALL_SEASON"),
        secondary_seasons=("VIRIPPU", "KHARIF"),
        min_recommended_area_ha=0.02,
        baseline_yield_min_t_ha=10.0,
        baseline_yield_point_t_ha=15.0,
        baseline_yield_max_t_ha=25.0,
        yield_data_sufficiency="PARTIAL",
        yield_notes="Composite category (e.g., Cowpea, Brinjal, Bhindi, Cucumber, Amaranthus): KAU/DES yields vary widely (10-25 t/ha) by species; select a specific vegetable for higher precision.",
        acidity_management_note="Apply lime based on SHC test when pH < 5.5 and incorporate compost/FYM for moisture retention.",
        source_ids=("kau_pop", "des_kerala_ecostat"),
        source_citations=(
            "KAU Package of Practices Recommendations: Crops (Vegetables composite 10-25 t/ha range)",
        ),
    ),
    "tapioca": CropAgronomicProfile(
        crop_id="tapioca",
        crop_name="Tapioca",
        canonical_market_name=COMMODITY_ALIASES.get("tapioca", "Cassava / Tapioca"),
        category="TUBER",
        preferred_soils=("LATERITE", "RED_LOAMY", "SANDY_LOAM"),
        tolerable_soils=("ALLUVIAL", "HILL_SOIL"),
        ph_optimal=(5.5, 6.5),
        ph_tolerable=(4.8, 7.2),
        nutrient_demand="MEDIUM",
        water_requirement="LOW",
        drainage_preference="WELL_DRAINED",
        irrigation_essential=False,
        rainfall_optimal_mm=(1000.0, 1800.0),
        rainfall_tolerable_mm=(700.0, 2400.0),
        temp_optimal_c=(25.0, 32.0),
        temp_tolerable_c=(20.0, 38.0),
        humidity_optimal_pct=(55.0, 80.0),
        suitable_seasons=("VIRIPPU", "KHARIF", "ALL_SEASON"),
        secondary_seasons=("MUNDAKAN", "RABI"),
        min_recommended_area_ha=0.04,
        baseline_yield_min_t_ha=35.0,
        baseline_yield_point_t_ha=42.5,
        baseline_yield_max_t_ha=45.0,
        yield_data_sufficiency="SUFFICIENT",
        yield_notes="DES Kerala (EARAS) Palakkad & state horticultural surveys document ~40-45 t/ha (~44,966 kg/ha in Palakkad datasets; lower ~25-35 t/ha under unirrigated rainfed laterites).",
        acidity_management_note="In acid laterite soils, KAU recommends basal lime @ 1,000 kg/ha (1 t/ha) plowed in prior to planting.",
        source_ids=("des_kerala_ecostat", "kau_pop"),
        source_citations=(
            "DES Kerala (EARAS) Palakkad Tapioca Productivity (~40-45 t/ha)",
            "KAU Package of Practices Recommendations: Crops (Cassava/Tapioca)",
        ),
    ),
    "ginger": CropAgronomicProfile(
        crop_id="ginger",
        crop_name="Ginger",
        canonical_market_name=COMMODITY_ALIASES.get("ginger(green)", "Ginger (Green)"),
        category="SPICE",
        preferred_soils=("RED_LOAMY", "LATERITE", "HILL_SOIL", "SANDY_LOAM"),
        tolerable_soils=("ALLUVIAL",),
        ph_optimal=(5.5, 6.5),
        ph_tolerable=(5.0, 7.0),
        nutrient_demand="HIGH",
        water_requirement="MEDIUM",
        drainage_preference="WELL_DRAINED",
        irrigation_essential=False,
        rainfall_optimal_mm=(1500.0, 2500.0),
        rainfall_tolerable_mm=(1000.0, 3000.0),
        temp_optimal_c=(22.0, 30.0),
        temp_tolerable_c=(18.0, 35.0),
        humidity_optimal_pct=(65.0, 85.0),
        suitable_seasons=("VIRIPPU", "KHARIF"),
        secondary_seasons=("MUNDAKAN",),
        min_recommended_area_ha=0.02,
        baseline_yield_min_t_ha=12.0,
        baseline_yield_point_t_ha=13.5,
        baseline_yield_max_t_ha=15.0,
        yield_data_sufficiency="PARTIAL",
        yield_notes="KAU Package of Practices green ginger yields average ~12-15 t/ha (wider 10-20 t/ha under high management; rhizome rot severely cuts yield under poor drainage).",
        acidity_management_note="Cannot tolerate waterlogging. KAU recommends lime/dolomite during Feb-Apr prep plus ZnSO4 (30 kg/ha) and Boron (2 kg/ha).",
        source_ids=("kau_pop", "icar_research"),
        source_citations=(
            "KAU Package of Practices Recommendations: Crops (Ginger: 12-15 t/ha)",
        ),
    ),
}

CROP_INPUT_ALIASES: Dict[str, str] = {
    "paddy": "paddy",
    "rice": "paddy",
    "paddy (dhan) common": "paddy",
    "paddy(dhan)(common)": "paddy",
    "banana": "banana",
    "banana (nendran)": "banana",
    "plantain": "banana",
    "coconut": "coconut",
    "groundnut": "groundnut",
    "peanut": "groundnut",
    "vegetables": "vegetables",
    "vegetable": "vegetables",
    "tapioca": "tapioca",
    "cassava": "tapioca",
    "cassava / tapioca": "tapioca",
    "ginger": "ginger",
    "ginger (green)": "ginger",
    "ginger(green)": "ginger",
}


class AgriculturalDataService:
    """Resolves official crop profiles, DB agronomic benchmarks, and regional soil/climate context."""

    @staticmethod
    def list_supported_crops() -> List[CropAgronomicProfile]:
        return list(KERALA_PALAKKAD_CROP_CATALOG.values())

    @staticmethod
    def get_crop_profile(crop_name: str) -> Optional[CropAgronomicProfile]:
        if not crop_name:
            return None
        key = CROP_INPUT_ALIASES.get(crop_name.strip().lower(), crop_name.strip().lower())
        return KERALA_PALAKKAD_CROP_CATALOG.get(key)

    @staticmethod
    def get_official_sources() -> List[Dict[str, Any]]:
        return list(OFFICIAL_DATA_SOURCES)

    @staticmethod
    def _shc_status_to_estimate(status: Optional[str], param: str) -> Optional[float]:
        """Converts ICAR SHC LOW/MEDIUM/HIGH categorical rating to conservative midpoint only if explicit."""
        if not status:
            return None
        s = status.strip().upper()
        if param == "nitrogen":
            return {"LOW": 210.0, "MEDIUM": 420.0, "HIGH": 600.0}.get(s)
        if param == "phosphorus":
            return {"LOW": 7.0, "MEDIUM": 17.5, "HIGH": 32.0}.get(s)
        if param == "potassium":
            return {"LOW": 90.0, "MEDIUM": 200.0, "HIGH": 340.0}.get(s)
        return None

    def resolve_environmental_context(
        self,
        *,
        state: Optional[str] = "Kerala",
        district: Optional[str] = "Palakkad",
        taluk: Optional[str] = None,
        block: Optional[str] = None,
        panchayat: Optional[str] = None,
        village: Optional[str] = None,
        geo_id: Optional[str] = None,
        plot_id: Optional[int] = None,
        latitude: Optional[float] = None,
        longitude: Optional[float] = None,
        coordinate_source: Optional[str] = None,
        season: Optional[str] = None,
        soil_type: Optional[str] = None,
        soil_ph: Optional[float] = None,
        nitrogen_kg_ha: Optional[float] = None,
        phosphorus_kg_ha: Optional[float] = None,
        potassium_kg_ha: Optional[float] = None,
        organic_carbon_pct: Optional[float] = None,
        drainage: Optional[str] = None,
        irrigation_available: Optional[bool] = None,
        water_source: Optional[str] = None,
        rainfall_mm: Optional[float] = None,
        temperature_c: Optional[float] = None,
        humidity_pct: Optional[float] = None,
        area_ha: Optional[float] = None,
        area_acres: Optional[float] = None,
        farmer_profile_id: Optional[int] = None,
        use_regional_soil_estimate: bool = False,
        allow_remote_soilgrids: bool = False,
        soil_data_quality: Optional[str] = None,
        soil_source_label: Optional[str] = None,
        soil_evidence_type: Optional[str] = None,
        soil_observation_date: Optional[str] = None,
        soil_retrieved_at: Optional[str] = None,
        soil_geographic_scope: Optional[str] = None,
        soil_confidence: Optional[str] = None,
        soil_limitations: Optional[List[str]] = None,
        field_provenance: Optional[Dict[str, str]] = None,
        db: Optional[Session] = None,
    ) -> Dict[str, Any]:
        """
        Combines verified user inputs with canonical soil/climate provenance resolution.
        Delegates soil lookup to SoilIngestor (no district-wide fallback or cross-village substitution).
        """
        norm_state = normalize_state_name(state) if state else "Kerala"
        norm_district = normalize_district_name(district) if district else "Palakkad"

        # Per-session memoization: the financial pipeline resolves this context
        # once per crop (suitability + yield), so identical parameter sets would
        # otherwise repeat identical SHC/soil/weather queries within one request.
        # Session.info is request-scoped, so entries can never leak across
        # requests or outlive the session's unit of work.
        _cache_key = None
        if db is not None:
            _cache_key = (
                norm_state, norm_district, taluk, block, panchayat, village,
                geo_id, plot_id, latitude, longitude, coordinate_source, season,
                soil_type, soil_ph, nitrogen_kg_ha, phosphorus_kg_ha,
                potassium_kg_ha, organic_carbon_pct, drainage,
                irrigation_available, water_source, rainfall_mm,
                temperature_c, humidity_pct, area_ha, area_acres,
                farmer_profile_id, use_regional_soil_estimate,
                allow_remote_soilgrids, soil_data_quality, soil_source_label,
                soil_evidence_type, soil_observation_date, soil_retrieved_at,
                soil_geographic_scope, soil_confidence,
                tuple(sorted((soil_limitations or []))),
                tuple(sorted((field_provenance or {}).items())),
            )
            _cache = db.info.setdefault("_env_ctx_cache", {})
            _hit = _cache.get(_cache_key)
            if _hit is not None:
                return copy.deepcopy(_hit)

        resolved_area_ha: Optional[float] = None
        if area_ha is not None:
            resolved_area_ha = float(area_ha)
        elif area_acres is not None:
            resolved_area_ha = round(float(area_acres) * 0.404686, 4)

        ctx: Dict[str, Any] = {
            "state": norm_state,
            "district": norm_district,
            "taluk": taluk.strip() if taluk else None,
            "block": block.strip() if block else None,
            "panchayat": panchayat.strip() if panchayat else None,
            "village": village.strip() if village else None,
            "geo_id": geo_id,
            "season": season.strip().upper() if season else None,
            "soil_type": soil_type.strip().upper().replace(" ", "_") if soil_type else None,
            "soil_ph": float(soil_ph) if soil_ph is not None else None,
            "nitrogen_kg_ha": float(nitrogen_kg_ha) if nitrogen_kg_ha is not None else None,
            "phosphorus_kg_ha": float(phosphorus_kg_ha) if phosphorus_kg_ha is not None else None,
            "potassium_kg_ha": float(potassium_kg_ha) if potassium_kg_ha is not None else None,
            "organic_carbon_pct": float(organic_carbon_pct) if organic_carbon_pct is not None else None,
            "drainage": drainage.strip().upper().replace(" ", "_") if drainage else None,
            "irrigation_available": irrigation_available,
            "water_source": water_source.strip().upper().replace(" ", "_") if water_source else None,
            "rainfall_mm": float(rainfall_mm) if rainfall_mm is not None else None,
            "temperature_c": float(temperature_c) if temperature_c is not None else None,
            "humidity_pct": float(humidity_pct) if humidity_pct is not None else None,
            "area_ha": resolved_area_ha,
            "provenance": {},
            "soil_resolution": None,
        }

        soil_field_keys = {
            "soil_type", "soil_ph", "nitrogen_kg_ha",
            "phosphorus_kg_ha", "potassium_kg_ha", "organic_carbon_pct", "drainage",
        }
        for k in (
            "soil_type", "soil_ph", "nitrogen_kg_ha", "phosphorus_kg_ha",
            "potassium_kg_ha", "organic_carbon_pct", "drainage",
            "irrigation_available", "water_source", "rainfall_mm",
            "temperature_c", "humidity_pct", "season", "area_ha",
        ):
            if ctx[k] is not None:
                # Caller-supplied per-field provenance (e.g. forwarded from an
                # earlier resolution that already attributed SHC/survey/
                # SoilGrids/weather evidence) always wins over the generic
                # FARMER_PROVIDED default for explicitly passed values.
                if field_provenance and k in field_provenance:
                    ctx["provenance"][k] = field_provenance[k]
                elif k in soil_field_keys and soil_data_quality:
                    ctx["provenance"][k] = (
                        f"{soil_data_quality}:{soil_source_label}"
                        if soil_source_label
                        else str(soil_data_quality)
                    )
                else:
                    ctx["provenance"][k] = DataQuality.FARMER_PROVIDED.value

        if soil_data_quality or soil_source_label or soil_evidence_type:
            ctx["soil_resolution"] = {
                "status": "AVAILABLE",
                "source": soil_source_label,
                "evidence_type": soil_evidence_type or soil_data_quality,
                "data_quality": soil_data_quality or DataQuality.FARMER_PROVIDED.value,
                "measurement_or_publication_date": soil_observation_date,
                "retrieved_at": soil_retrieved_at,
                "geographic_coverage": {"scope": soil_geographic_scope} if soil_geographic_scope else None,
                "confidence": soil_confidence,
                "limitations": list(soil_limitations or []),
            }

        # Descriptive water_source strings (Canal, Well, Pond, Rainfed) must never
        # manufacture an operational irrigation_available assertion or claim FARMER_PROVIDED.

        def _apply_resolved_soil(res: Dict[str, Any]) -> List[str]:
            """Apply a resolved soil result; returns the context keys it populated."""
            filled: List[str] = []
            if not res:
                return filled
            if ctx["soil_resolution"] is None or (
                res.get("status") == "AVAILABLE"
                and res.get("source_classification") == "FARMER_LABORATORY"
            ):
                ctx["soil_resolution"] = {
                    "status": res.get("status"),
                    "source": res.get("source"),
                    "source_classification": res.get("source_classification"),
                    "evidence_type": res.get("evidence_type"),
                    "data_quality": res.get("data_quality"),
                    "measurement_or_publication_date": res.get("measurement_or_publication_date"),
                    "retrieved_at": res.get("retrieved_at"),
                    "geographic_coverage": res.get("geographic_coverage"),
                    "spatial_resolution": res.get("spatial_resolution"),
                    "is_plot_specific": res.get("is_plot_specific"),
                    "confidence": res.get("confidence"),
                    "limitations": res.get("limitations"),
                    "recommended_action": res.get("recommended_action"),
                    "total_nitrogen_cg_per_kg": res.get("total_nitrogen_cg_per_kg"),
                    "total_nitrogen_unit": res.get("total_nitrogen_unit"),
                }

            if res.get("status") != "AVAILABLE":
                return filled

            src_cls = res.get("source_classification")
            if src_cls == "FARMER_LABORATORY":
                lab_name = res.get("source") or "Farmer Soil Health Card"
                if ctx["soil_ph"] is None and res.get("ph_level") is not None:
                    ctx["soil_ph"] = float(res["ph_level"])
                    ctx["provenance"]["soil_ph"] = f"SHC_LAB:{lab_name}"
                    filled.append("soil_ph")
                if ctx["organic_carbon_pct"] is None and res.get("organic_carbon_percent") is not None:
                    ctx["organic_carbon_pct"] = float(res["organic_carbon_percent"])
                    ctx["provenance"]["organic_carbon_pct"] = f"SHC_LAB:{lab_name}"
                    filled.append("organic_carbon_pct")
                for nutrient, attr in (
                    ("nitrogen_kg_ha", "nitrogen_status"),
                    ("phosphorus_kg_ha", "phosphorus_status"),
                    ("potassium_kg_ha", "potassium_status"),
                ):
                    if ctx[nutrient] is None:
                        status_val = res.get(attr)
                        est = self._shc_status_to_estimate(status_val, nutrient.split("_")[0])
                        if est is not None:
                            ctx[nutrient] = est
                            ctx["provenance"][nutrient] = f"SHC_STATUS:{status_val}"
                            filled.append(nutrient)
                return filled

            # Tier 2 (Matched Official Local Survey) or Tier 3 (SoilGrids v2.0 250m)
            source_tag = res.get("source") or src_cls or "Soil Intelligence"
            mapping = {
                "soil_texture": "soil_type",
                "ph_level": "soil_ph",
                "organic_carbon_percent": "organic_carbon_pct",
                "nitrogen_kg_per_hectare": "nitrogen_kg_ha",
                "phosphorus_kg_per_hectare": "phosphorus_kg_ha",
                "potassium_kg_per_hectare": "potassium_kg_ha",
            }
            for src_k, dst_k in mapping.items():
                if ctx[dst_k] is None and res.get(src_k) is not None:
                    val = res[src_k]
                    ctx[dst_k] = str(val).upper().replace(" ", "_") if dst_k == "soil_type" else float(val)
                    ctx["provenance"][dst_k] = f"{DataQuality.ESTIMATED.value}:{source_tag}"
                    filled.append(dst_k)
            return filled

        # 1. Unified soil resolution via SoilIngestor (Tier 1 SHC when farmer_profile_id present;
        #    Tier 2 local survey & Tier 3 SoilGrids ONLY when use_regional_soil_estimate=True)
        if (db is not None and farmer_profile_id is not None) or use_regional_soil_estimate:
            primary_res = soil_ingestor.resolve_soil_with_provenance(
                db,
                farmer_profile_id=farmer_profile_id if db is not None else None,
                plot_id=plot_id,
                state=norm_state,
                district=norm_district,
                taluk=taluk,
                block=block,
                panchayat=panchayat,
                village=village,
                geo_id=geo_id,
                latitude=latitude,
                longitude=longitude,
                coordinate_source=coordinate_source,
                allow_remote_soilgrids=allow_remote_soilgrids,
                allow_survey_fallback=use_regional_soil_estimate,
                allow_geospatial_fallback=use_regional_soil_estimate,
            )
            _apply_resolved_soil(primary_res)

            if (
                use_regional_soil_estimate
                and primary_res.get("source_classification") == "FARMER_LABORATORY"
                and any(
                    ctx[k] is None
                    for k in ("soil_type", "soil_ph", "organic_carbon_pct", "nitrogen_kg_ha", "phosphorus_kg_ha", "potassium_kg_ha")
                )
            ):
                fallback_res = soil_ingestor.resolve_soil_with_provenance(
                    db,
                    farmer_profile_id=None,
                    plot_id=plot_id,
                    state=norm_state,
                    district=norm_district,
                    taluk=taluk,
                    block=block,
                    panchayat=panchayat,
                    village=village,
                    geo_id=geo_id,
                    latitude=latitude,
                    longitude=longitude,
                    coordinate_source=coordinate_source,
                    allow_remote_soilgrids=allow_remote_soilgrids,
                    allow_survey_fallback=True,
                    allow_geospatial_fallback=True,
                )
                if fallback_res.get("status") == "AVAILABLE":
                    supplemented_fields = _apply_resolved_soil(fallback_res)
                    if supplemented_fields and ctx.get("soil_resolution") is not None:
                        # Mixed-evidence aggregate: keep field-level provenance labels and
                        # describe both contributing sources in the aggregate metadata.
                        agg = ctx["soil_resolution"]
                        agg["evidence_type"] = "HYBRID"
                        agg["hybrid"] = True
                        agg["supplemented_fields"] = supplemented_fields
                        agg["supplemented_by"] = {
                            "source_classification": fallback_res.get("source_classification"),
                            "source": fallback_res.get("source"),
                            "evidence_type": fallback_res.get("evidence_type"),
                            "data_quality": fallback_res.get("data_quality"),
                            "geographic_coverage": fallback_res.get("geographic_coverage"),
                            "confidence": fallback_res.get("confidence"),
                            "limitations": fallback_res.get("limitations"),
                        }

        # 3. Optional Historical Weather DB aggregation when climate params omitted
        if db is not None and (ctx["rainfall_mm"] is None or ctx["temperature_c"] is None or ctx["humidity_pct"] is None):
            today = today_ist()
            query = (
                db.query(WeatherObservation)
                .filter(
                    WeatherObservation.district.ilike(norm_district),
                    WeatherObservation.state.ilike(norm_state),
                    WeatherObservation.validation_status == ValidationStatus.VALID.value,
                    WeatherObservation.observation_type == "HISTORICAL_DAILY",
                    WeatherObservation.observation_date >= today - timedelta(days=30),
                    WeatherObservation.observation_date < today,
                )
            )
            if latitude is not None and longitude is not None:
                query = query.filter(
                    WeatherObservation.latitude.between(latitude - 0.05, latitude + 0.05),
                    WeatherObservation.longitude.between(longitude - 0.05, longitude + 0.05),
                )
            # A daily total may be reported by multiple stations or providers.
            by_date = {}
            for row in query.order_by(WeatherObservation.id.desc()):
                by_date.setdefault(row.observation_date, row)
            obs_rows = list(by_date.values())
            if obs_rows:
                rains = [float(r.rainfall_mm) for r in obs_rows if r.rainfall_mm is not None]
                temps = [float(r.temp_mean_c) for r in obs_rows if r.temp_mean_c is not None]
                hums = [float(r.relative_humidity_pct) for r in obs_rows if r.relative_humidity_pct is not None]
                if ctx["rainfall_mm"] is None and len(rains) >= 30:
                    # Scale observed sample sum proportionally only for full >=30 day block
                    ctx["rainfall_mm"] = round(sum(rains), 1)
                    ctx["provenance"]["rainfall_mm"] = f"{DataQuality.HISTORICAL.value}:weather_observations({len(rains)}d)"
                if ctx["temperature_c"] is None and temps:
                    ctx["temperature_c"] = round(sum(temps) / len(temps), 1)
                    ctx["provenance"]["temperature_c"] = f"{DataQuality.HISTORICAL.value}:weather_observations({len(temps)}d)"
                if ctx["humidity_pct"] is None and hums:
                    ctx["humidity_pct"] = round(sum(hums) / len(hums), 1)
                    ctx["provenance"]["humidity_pct"] = f"{DataQuality.HISTORICAL.value}:weather_observations({len(hums)}d)"

        if _cache_key is not None:
            _cache[_cache_key] = copy.deepcopy(ctx)
        return ctx

    @staticmethod
    def get_db_yield_and_suitability_benchmarks(
        db: Optional[Session],
        crop_name: str,
        state: str,
        district: str,
    ) -> Dict[str, Any]:
        """Reads verified CropSuitability and CropCost rows from DB when populated (returns empty if tables are empty)."""
        if db is None:
            return {"suitability_rows": [], "cost_row": None}

        suit_rows = (
            db.query(CropSuitability)
            .filter(
                CropSuitability.crop_name.ilike(f"%{crop_name}%"),
                CropSuitability.state.ilike(f"%{state}%"),
                CropSuitability.district.ilike(f"%{district}%"),
            )
            .all()
        )
        cost_row = (
            db.query(CropCost)
            .filter(
                CropCost.crop_name.ilike(f"%{crop_name}%"),
                CropCost.state.ilike(f"%{state}%"),
                CropCost.district.ilike(f"%{district}%"),
            )
            .order_by(CropCost.created_at.desc())
            .first()
        )
        return {"suitability_rows": suit_rows, "cost_row": cost_row}


agricultural_data_service = AgriculturalDataService()
